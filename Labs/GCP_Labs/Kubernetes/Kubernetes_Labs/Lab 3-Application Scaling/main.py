import hashlib
import socket

from fastapi import FastAPI, Query

app = FastAPI()
POD = socket.gethostname()

CONCLUSIONS = [
    "They definitely hate you.",
    "You did leave the stove on. Go check again. And again.",
    "It's fine. (It is not fine.)",
    "That thing you said in 2014? They still remember.",
    "Reply 'haha' and lie awake until 3am.",
    "The 'per my last email' was about you.",
    "Your houseplant is disappointed in you.",
    "Everyone noticed. Nobody will ever mention it.",
]


@app.get("/")
def root():
    return {"message": "The Overthinker API. Try /overthink?thought=did I leave the stove on&anxiety=7", "pod": POD}


@app.get("/overthink")
def overthink(thought: str = Query("did I leave the stove on", max_length=200),
              anxiety: int = Query(5, ge=1, le=10)):
    spirals = anxiety * 10_000
    digest = thought.encode()
    for _ in range(spirals):  # real CPU burn, so the HPA has something to react to
        digest = hashlib.sha256(digest).digest()
    return {
        "pod": POD,
        "thought": thought,
        "anxiety": anxiety,
        "spirals": spirals,
        "conclusion": CONCLUSIONS[digest[0] % len(CONCLUSIONS)],
    }
