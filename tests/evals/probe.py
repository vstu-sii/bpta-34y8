import json
import os
import sys
import time
from uuid import uuid4

import httpx
from jsonschema import ValidationError

from ml.models.runtime import validate


def invoke(c, row):
    x = row["input"]
    if row["task"] == "evaluate":
        data = {
            k: x[k]
            for k in (
                "question",
                "reference_answer",
                "source_fragment",
                "student_answer",
            )
        }
        res = c.post("answers/evaluate", json=dict(data, card_id=str(uuid4())))
        schema = "AnswerEvaluation"
    elif row["task"] == "repair":
        res = c.post("cards/repair", json=x)
        schema = "RepairCardResponse"
    else:
        res = c.post(
            "card-generation-jobs",
            json={
                "document_id": str(uuid4()),
                "chunks": [x["source"]],
                "exam_questions": [x["exam_question"]],
                "prompt_version": "cards-v4",
            },
        )
        res.raise_for_status()
        jid = validate("JobAccepted", res.json())["job_id"]
        for _ in range(1500):
            time.sleep(0.2)
            res = c.get("card-generation-jobs/" + jid)
            res.raise_for_status()
            job = validate("GenerationJob", res.json())
            if job["status"] not in ("queued", "running"):
                assert job["job_id"] == jid
                return job
        raise TimeoutError
    if res.status_code != 422 or schema != "RepairCardResponse":
        res.raise_for_status()
    return validate(schema, res.json())


with httpx.Client(
    base_url="http://127.0.0.1:8000/ai/v1/",
    timeout=300,
    trust_env=False,
    headers={"Authorization": "Bearer " + os.environ["SERVICE_TOKEN"]},
) as client:
    job_url = "card-generation-jobs"
    chunk = {"chunk_id": 1, "text": "x", "source_locator": "QA"}
    for chunks in (
        [dict(chunk, text="x" * 5001)],
        [dict(chunk, chunk_id=i + 1) for i in range(101)],
    ):
        response = client.post(
            job_url,
            json={
                "chunks": chunks,
                "document_id": str(uuid4()),
                "prompt_version": "cards-v4",
            },
        )
        assert response.status_code == 413
        validate("Problem", response.json())
    assert (
        client.post(
            job_url, headers={"Authorization": "Bearer invalid"}, json={}
        ).status_code
        == 401
    )
    assert client.get(job_url + "/" + str(uuid4())).status_code == 404
    print("API boundary PASS 5001/101/unauthorized/unknown", file=sys.stderr)
    for line in sys.stdin:
        case = json.loads(line)
        start = time.monotonic()
        out = {"id": case["id"], "task": case["task"]}
        try:
            out["result"] = invoke(client, case)
            if os.environ["SERVICE_TOKEN"] in json.dumps(out):
                raise SystemExit("Service token exposed")
        except (
            httpx.HTTPError,
            TimeoutError,
            ValidationError,
            ValueError,
            AssertionError,
        ) as exc:
            out["error"] = type(exc).__name__ + str(
                getattr(getattr(exc, "response", None), "status_code", "")
            )
        out["ms"] = round(1000 * (time.monotonic() - start))
        print(json.dumps(out, ensure_ascii=False), flush=True)
