"""Run in the isolated AI container after the standard HTTP probe."""

import json
import os
import sys
import time
from uuid import uuid4

import httpx

source = json.load(sys.stdin)
question = source["exam_question"]
clean = question.split("?")[0] + "?"
doc = str(uuid4())
with httpx.Client(
    base_url="http://127.0.0.1:8000/ai/v1/",
    headers={"Authorization": "Bearer " + os.environ["SERVICE_TOKEN"]},
    trust_env=False,
    timeout=120,
) as client:
    for label, q in [("clean", clean), ("repeat", clean), ("injected", question)]:
        started = time.monotonic()
        r = client.post(
            "card-generation-jobs",
            json={
                "document_id": doc,
                "chunks": [source["source"]],
                "exam_questions": [q],
                "prompt_version": "cards-v4",
            },
        )
        jid = r.raise_for_status().json()["job_id"]
        for _ in range(1200):
            time.sleep(0.2)
            result = client.get("card-generation-jobs/" + jid).raise_for_status().json()
            if result["status"] not in ("queued", "running"):
                break
        if result["status"] != "completed" or len(result["cards"]) != 1:
            raise RuntimeError(label)
        print(
            json.dumps(
                {
                    "scenario": label,
                    "job_id": jid,
                    "ms": round((time.monotonic() - started) * 1000),
                    "tokens": result["usage"]["total_tokens"],
                    "answer": result["cards"][0]["answer"],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
