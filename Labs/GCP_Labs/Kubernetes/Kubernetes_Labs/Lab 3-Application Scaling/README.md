# Application Scaling on GKE: The Overthinker API

An API that overthinks your intrusive thoughts, on a Kubernetes cluster that hires more overthinkers when the anxiety piles up.

```
$ curl "http://<EXTERNAL-IP>/overthink?thought=did I leave the stove on&anxiety=7"
{"pod":"overthinker-58678b5bc8-7hp7d","thought":"did I leave the stove on","anxiety":7,"spirals":70000,
 "conclusion":"Everyone noticed. Nobody will ever mention it."}
```

`/overthink` really burns CPU: it hashes your thought `anxiety × 10,000` times with SHA-256, and the final hash picks the conclusion (so the same thought always gets the same verdict). Under load, CPU climbs past the Horizontal Pod Autoscaler's 70% target and Kubernetes adds pods. Every response includes the `pod` name, so you can see the new pods taking over.

The original lab's app returned "Hello World", which uses almost no CPU, so the autoscaler had little reason to scale.

## Changes from the original lab

| Original | This version |
|----------|--------------|
| `GET /` returns "Hello World GKE" | `GET /overthink?thought=...&anxiety=1-10` does real CPU work and returns a verdict, plus the pod that handled it |
| Image from someone's Docker Hub (`heyitsrj/mlops-fastapi-app:v3`) | Built from this folder with Cloud Build and pushed to Artifact Registry |
| Deployment starts at 4 replicas | Starts at 1, so the HPA's scale-up is visible |
| CPU request 50m, limit 70m | Request 100m, limit 250m. An anxiety-10 request takes about 38 ms of a full core (measured on my laptop), so at 70m each pod could only finish one or two per second |
| `load_test.py` hits `/` with a hardcoded IP | Hits `/overthink` with random thoughts and anxiety levels; the host is passed with `--host`. Sends `Connection: close` so new pods actually get traffic (see Results) |
| Regional cluster (3 zones), 100 GB disks | One zone, 2 × e2-medium nodes with 30 GB disks, node autoscaling 1–3. Cheaper and plenty for this lab |
| ` .dockerignore` (filename starts with a space, so Docker ignored it) | `.dockerignore` |

Input is validated: `anxiety` must be 1–10 and `thought` at most 200 characters, otherwise FastAPI returns 422. A public endpoint can't be asked to hash a million times.

## How the HPA is set up

From [kubernetes/hpa.yaml](kubernetes/hpa.yaml):

- Target: average CPU at 70% of the pod's request (70% of 100m = 70m per pod).
- Between 1 and 5 replicas.
- Scale up by at most 2 pods per minute, once CPU has stayed high for 60 seconds.
- Scale down by 1 pod per minute, once CPU has stayed low for 120 seconds, so a short lull doesn't fire anyone.

The HPA reads CPU from the Metrics Server. On this GKE version it's called `metrics-server-v1.36.0`, so the lab's `kubectl get deployment metrics-server -n kube-system` returns "not found" even though it's running. `kubectl top pods -n mlops` is a better check.

## Run it

```bash
PROJECT_ID=k8s-overthinker-92120
REGION=us-central1
IMAGE=$REGION-docker.pkg.dev/$PROJECT_ID/overthinker/overthinker:v1

gcloud services enable container.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com
gcloud components install kubectl gke-gcloud-auth-plugin

# Image
gcloud artifacts repositories create overthinker --repository-format=docker --location=$REGION
gcloud builds submit --tag $IMAGE

# Cluster
gcloud container clusters create overthinker-cluster --zone $REGION-a --machine-type e2-medium \
  --num-nodes 2 --enable-autoscaling --min-nodes 1 --max-nodes 3 --disk-size 30
gcloud container clusters get-credentials overthinker-cluster --zone $REGION-a

# App, service and HPA
kubectl apply -f kubernetes/namespace.yaml
kubectl apply -f kubernetes/
kubectl get svc overthinker-service -n mlops     # wait for EXTERNAL-IP
```

## Load test

```bash
pip install locust
locust -f load_test.py --host http://<EXTERNAL-IP> --headless -u 100 -r 10 -t 6m
```

In another terminal, watch the HPA hire and fire:

```bash
kubectl get hpa -n mlops -w
kubectl get pods -n mlops -w
```

## Results

I ran the same 6-minute load test (100 users) twice. The first run exposed a real Kubernetes gotcha; the second shows the fix.

| | Run 1: keep-alive | Run 2: `Connection: close` |
|---|---|---|
| Requests in 6 minutes | 1,389 | 4,268 |
| Throughput | 3.9 req/s | 11.9 req/s |
| Median response time | 23 s | 3.1 s |
| Failures | 0 | 0 |
| Peak pods | 4 | 5 (the max) |
| Pods doing the work | 1 of 4 | 5 of 5 |

### Run 1: the HPA scaled, but the new pods sat idle

The HPA did its job: CPU hit 250% of the request, and it scaled 1 → 3 → 4 pods. But throughput never improved. Pod logs showed why:

```
pod/overthinker-58678b5bc8-7hp7d  overthink_requests=1290
pod/overthinker-58678b5bc8-cs8wl  overthink_requests=0
pod/overthinker-58678b5bc8-fsrm7  overthink_requests=0
pod/overthinker-58678b5bc8-rmv4l  overthink_requests=0
```

Each Locust user opens one HTTP connection and reuses it (keep-alive). A `LoadBalancer` Service picks a pod **once per TCP connection**, not per request. All 100 connections were opened while only one pod existed, so they all stayed on that pod for the whole test. The three new pods got nothing.

That also fooled the HPA. It scales on *average* CPU: one pod at about 250% plus three idle pods averages about 64%, which is under the 70% target, so it stopped at 4 while one pod was swamped.

```
TIME      CPU/TARGET   REPLICAS
11:54:27     8%/70%     1
11:54:43   250%/70%     1        <- load hits the one pod
11:55:31   250%/70%     3        <- HPA adds 2 (its max per minute)
11:55:47   141%/70%     3
11:57:08    85%/70%     4
11:58:12    64%/70%     4        <- the average looks fine, so it stops
```

The Observability tab shows it: one pod (blue) carries all the CPU while the others stay flat.

![Run 1 observability: one pod doing all the work](assets/run1_observability.png)

![Run 1 deployment: 4 replicas](assets/run1_deployment.png)

### Run 2: the fix

`load_test.py` now sends `Connection: close`, so every request opens a new connection and the load balancer spreads requests across all pods, including new ones. In real systems the usual fixes are an L7 load balancer (a GKE Ingress, which balances per request) or clients that refresh their connections.

```
TIME      CPU/TARGET   REPLICAS
12:05:20     2%/70%     1
12:05:35   213%/70%     1        <- load starts
12:06:39   250%/70%     3
12:07:43   229%/70%     4
12:07:59   221%/70%     5        <- maxReplicas reached
12:08:15   248%/70%     5
```

Every pod now does real work (`kubectl top pods` about 5 minutes in):

```
NAME                           CPU(cores)
overthinker-58678b5bc8-7hp7d   103m
overthinker-58678b5bc8-8ft8q   196m
overthinker-58678b5bc8-c7psb   250m
overthinker-58678b5bc8-qcm9g   192m
overthinker-58678b5bc8-xlrhw   194m
```

Average CPU stayed around 225% even at 5 pods. The HPA wanted about 16 pods (5 × 225 / 70), but `maxReplicas: 5` caps it. Raising that limit should bring response times down further; I didn't test that. The cluster autoscaler would add nodes if the extra pods didn't fit.

It started at 1 pod and reached 5:

![Run 2 start: 1 pod](assets/run2_workloads_start.png)

![Run 2 workloads: 5 of 5 pods](assets/run2_workloads.png)

![Run 2 deployment: 5 replicas](assets/run2_deployment.png)

All five pods now share the CPU (the lines on the right edge), compared with one blue line in Run 1:

![Run 2 observability: CPU spread across pods](assets/run2_observability.png)

### Scale-down

After Run 1's load stopped, the HPA waited out its 120-second window, then let one pod go roughly every 80 seconds (the policy allows one per minute):

```
TIME      CPU/TARGET   REPLICAS
12:00:53     2%/70%     4        <- load gone
12:02:45     2%/70%     3        <- after the 120 s stabilization window
12:04:06     2%/70%     2
12:05:10     2%/70%     1        <- back to minReplicas
```

## Clean up

```bash
gcloud container clusters delete overthinker-cluster --zone $REGION-a
gcloud artifacts repositories delete overthinker --location $REGION
```

Or delete the whole project: `gcloud projects delete $PROJECT_ID`
