"""Test-only HTTP fixture. Never include it in the local or demo Compose stack."""

import uuid
from datetime import UTC, datetime

from fastapi import FastAPI, Header, HTTPException

from backend.agent import valid

app = FastAPI()
jobs = {}
usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "latency_ms": 0}


def check(token, kind, data):
    if token != "Bearer fixture" or not valid(kind, data):
        raise HTTPException(400)


@app.post("/ai/v1/card-generation-jobs", status_code=202)
def create(data: dict, authorization: str = Header()):
    check(authorization, "CreateGenerationJobRequest", data)
    key = str(uuid.uuid4())
    jobs[key] = data
    return {"job_id": key, "status": "queued", "created_at": datetime.now(UTC)}


@app.get("/ai/v1/card-generation-jobs/{key}")
def poll(key: str):
    data = jobs[key]
    ch = data["chunks"][0]
    c = {
        "question": data["exam_questions"][0],
        "answer": ch["text"][:100],
        "source_fragment": ch["text"][:100],
        "source_page": ch["source_page"],
        "source_locator": ch["source_locator"],
        "chunk_id": ch["chunk_id"],
        "approval_status": "pending",
        "card_type": "short_qa",
        "formula": None,
        "variables": [],
    }
    return {
        "job_id": key,
        "document_id": data["document_id"],
        "status": "completed",
        "total_chunks": len(data["chunks"]),
        "completed_chunks": len(data["chunks"]),
        "cards": [c],
        "chunk_errors": [],
        "usage": usage,
    }


@app.post("/ai/v1/answers/evaluate")
def evaluate(data: dict, authorization: str = Header()):
    check(authorization, "EvaluateAnswerRequest", data)
    confident = data["student_answer"] == "dispute-test"
    return {
        "status": "correct",
        "explanation": "Test fixture",
        "matched_points": [],
        "missing_points": [],
        "factual_errors": [],
        "confidence": 0.95 if confident else 0.4,
        "requires_self_check": not confident,
        "usage": usage,
    }
