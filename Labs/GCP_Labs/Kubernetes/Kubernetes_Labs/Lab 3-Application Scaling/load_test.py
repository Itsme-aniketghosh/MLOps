"""Locust load test: floods the Overthinker API with intrusive thoughts.

Web UI:   locust -f load_test.py --host http://<EXTERNAL-IP>
Headless: locust -f load_test.py --host http://<EXTERNAL-IP> --headless -u 100 -r 10 -t 6m
"""
import random

from locust import HttpUser, between, task

THOUGHTS = [
    "did I leave the stove on",
    "was that wave meant for me",
    "why did they reply 'k'",
    "do my coworkers actually like me",
    "is my code secretly bad",
    "did I lock the door",
    "should I have said 'you too' to the waiter",
    "what if the HPA doesn't scale",
]


class Overthinker(HttpUser):
    wait_time = between(1, 2)

    def on_start(self):
        # The LoadBalancer picks a pod per TCP connection, so reused keep-alive connections
        # stay glued to whichever pods existed at the start and new pods get nothing
        self.client.headers["Connection"] = "close"

    @task(10)
    def overthink(self):
        params = {"thought": random.choice(THOUGHTS), "anxiety": random.randint(1, 10)}
        self.client.get("/overthink", params=params, name="/overthink")

    @task(1)
    def root(self):
        self.client.get("/")
