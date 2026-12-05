# Advanced Kubeflow Lab: The Loan Shark's Data Detective

A Kubeflow pipeline that predicts who will default on a loan. Before training, a detective step goes through the applicants and finds the ones who can't exist. After training, it puts the riskiest real applicants on a Wall of Shame.

```
Age 144, earns $6,000,000, wants $5,000 for 'personal reasons'. At that income, you are the bank.
Age 22 with 123 years of work experience. Started working 101 years before being born.
```

Both of those are real rows in the lab's `credit_risk_dataset.csv`. The original pipeline trained on them without noticing.

## Changes from the original lab

| Original | This version |
|----------|--------------|
| 7 steps: load, split, preprocess, train XGBoost, convert to daal4py, evaluate, ROC curve | Two new steps: `data_detective` (before the split) and `wall_of_shame` (after inference) |
| Trains on every row | `drop_junk` parameter: `true` drops the impossible rows before training, `false` keeps them, so you can compare the two |
| `load_data` always adds synthetic rows | `data_size=0` (the new default) skips that and uses the real 32,581 rows. The impossible rows are only interesting if they're real |
| Installs `daal4py` from PyPI | That package stopped at 2024.7 and breaks with current scikit-learn (`No module named 'sklearn.utils._joblib'`). daal4py now ships inside `scikit-learn-intelex` |
| `d4p.get_gbt_model_from_xgboost(...)` | Removed from daal4py. `d4p.mb.convert_model(clf)` replaces it, and the inference step calls `predict_proba` on the result. I checked it against plain XGBoost in a pod: the probabilities match to within 3e-8 |
| "Upload the data to a bucket and make it public" | The CSV is already public in this repo, so `data_url` points at its raw GitHub URL |
| Full Kubeflow platform | Kubeflow Pipelines on its own (standalone install, 2.18.3). This lab only needs Pipelines, and it fits on two nodes |

## The two new steps

### `data_detective`

It flags four kinds of impossible row:

| Rule | Check | Found |
|------|-------|------:|
| Older than 100 | `person_age > 100` | 5 |
| Worked longer than they've been alive | `person_emp_length > person_age - 14` | 2 |
| The math doesn't add up | `loan_amnt / person_income` is more than 0.05 away from the row's own `loan_percent_income` | 68 |
| Clones | exact duplicate rows | 165 |

That's 240 rows (0.74%) in total. Applicants earning $1M or more get roasted in a "Suspicious but legal" section but stay in the data, because being rich isn't impossible.

It writes a Markdown **case file** that shows up in the Kubeflow UI, logs `rows_inspected`, `rows_flagged` and `rows_to_training` as metrics, and passes the cleaned (or untouched) data on to the split.

### `wall_of_shame`

It joins the raw test rows with the model's predictions and writes two lists:

- **Riskiest applicant for each loan purpose**, with the reason the model probably didn't like them (borrowing 40%+ of their income, a loan bigger than their salary, an 18%+ interest rate, grade E–G, or a past default) and whether they actually defaulted.
- **Plot twists**: the `shame_top_n` applicants the model was most sure would default, who paid it back anyway.

## Run it

```bash
gcloud services enable container.googleapis.com
gcloud container clusters create kfp-cluster --zone us-central1-a \
  --machine-type e2-standard-4 --num-nodes 2 --disk-size 50
gcloud container clusters get-credentials kfp-cluster --zone us-central1-a

# Kubeflow Pipelines, standalone
v=2.18.3
kubectl apply -k "github.com/kubeflow/pipelines/manifests/kustomize/cluster-scoped-resources?ref=$v"
kubectl wait --for condition=established --timeout=120s crd/applications.app.k8s.io
kubectl apply -k "github.com/kubeflow/pipelines/manifests/kustomize/env/platform-agnostic?ref=$v"
kubectl wait --for=condition=available --timeout=600s deployment --all -n kubeflow

kubectl port-forward -n kubeflow svc/ml-pipeline-ui 8080:80   # UI at http://localhost:8080
```

Compile and upload:

```bash
pip install kfp==2.18.3
python model.py            # writes model_pipeline.yaml
```

In the UI, upload `model_pipeline.yaml` as a pipeline and start a run with:

- `data_url`: `https://raw.githubusercontent.com/Itsme-aniketghosh/MLOps/main/Labs/GCP_Labs/Kubernetes/Kubeflow_Labs/Lab3-Advanced_Lab/credit_risk_dataset.csv`
- `data_size`: `0`
- `drop_junk`: `true` for one run, `false` for another
- `shame_top_n`: `5`

Or do the same from Python with `kfp.Client(host="http://localhost:8080").run_pipeline(...)`.

## Results

Both runs succeeded. The graph has 9 steps. The cloud icons mean Kubeflow reused cached results from an earlier run: when a step's code and inputs haven't changed, Kubeflow doesn't run it again. Only the daal4py steps changed, so only they and the steps after them ran.

![Pipeline graph](assets/pipeline_graph.png)

### Case file

Click `case_file` under `data-detective` and open the Visualization tab:

![Case file](assets/case_file.png)

### Did dropping the junk help?

Not really. From the Compare runs page:

| | `drop_junk=true` | `drop_junk=false` |
|---|---:|---:|
| Rows sent to training | 32,341 | 32,581 |
| AUC | 0.9477 | 0.9472 |
| Accuracy | 93.40% | 93.62% |

![Compare runs](assets/compare_runs.png)

AUC went up a little when the junk was dropped, and accuracy went down a little. Both changes are tiny. 240 rows out of 32,581 aren't enough to move a gradient-boosted model, and a decision tree just lumps a 144-year-old in with the other oldest applicants. One thing that may flatter the `false` run: with the 165 clones kept, some test rows have an exact twin in the training set, which is easy accuracy. Either way, the junk rows don't hurt the score. The point of cleaning them out is that nobody should trust a dataset with 144-year-old applicants in it.

### ROC curve

![ROC curve](assets/roc_curve.png)

### Wall of Shame

Every loan purpose's riskiest applicant really did default. The model was sure about all of them, at 99.9% or higher. The plot twists are more interesting: the model gave them 79–86% and they paid it back. Four of the five had defaulted before, which is the feature the model leaned on.

![Wall of Shame](assets/wall_of_shame.png)

## Clean up

```bash
gcloud container clusters delete kfp-cluster --zone us-central1-a
```

Or delete the whole project.
