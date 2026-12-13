import os
import uuid

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import agent, main
from backend.materials import parse
from backend.models.db import connect, migrate


def test_limits():
    data = ("слово " * 1200).encode()
    src, _, chunks = parse("a.md", data, "q.txt", b"Q")
    assert (
        "".join(c[-1] for c in chunks) == src
        and max(len(c[-1]) for c in chunks) <= 5000
    )
    with pytest.raises(HTTPException):
        parse("a.txt", data, "b.txt", b"A\na ")
    with pytest.raises(HTTPException):
        parse("a.txt", b"x" * 200001, "b.txt", b"Q")


@pytest.fixture
def client(monkeypatch):
    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("set TEST_DATABASE_URL to disposable Postgres")
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setenv("SERVICE_TOKEN", "test")
    monkeypatch.setattr(main, "DEMO", False)
    monkeypatch.setattr(main, "ORIGIN", "https://testserver")
    migrate()
    migrate()
    return TestClient(main.app, base_url=main.ORIGIN, headers={"Origin": main.ORIGIN})


@pytest.mark.parametrize("scenario", ["dispute", "timeout", "ai", "low", "partial"])
def test_cycle(client, monkeypatch, scenario):
    remote = str(uuid.uuid4())
    submissions = []
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "latency_ms": 1,
    }

    def mock(method, url, json, **kw):
        assert (
            kw["headers"]["Authorization"] == "Bearer test"
            and "ai-service-local" in url
        )
        if method == "GET":
            c = {
                "question": "Q",
                "answer": "reference",
                "source_fragment": "source",
                "source_page": None,
                "source_locator": "block:1/part:1",
                "chunk_id": 1,
                "approval_status": "pending",
                "card_type": "short_qa",
                "formula": None,
                "variables": [],
            }
            return httpx.Response(
                200,
                json={
                    "job_id": remote,
                    "document_id": d,
                    "status": "completed",
                    "total_chunks": 1,
                    "completed_chunks": 1,
                    "cards": [c, c, {}, dict(c, source_fragment="absent")]
                    if scenario == "partial" and len(submissions) == 1
                    else [c, c],
                    "chunk_errors": [],
                    "usage": usage,
                },
            )
        if "evaluate" in url:
            assert agent.valid("EvaluateAnswerRequest", json)
            if scenario == "timeout":
                return httpx.Response(503)
            return httpx.Response(
                200,
                json={
                    "status": "correct",
                    "explanation": "ok",
                    "matched_points": [],
                    "missing_points": [],
                    "factual_errors": [],
                    "confidence": 0.5 if scenario == "low" else 0.9,
                    "requires_self_check": False,
                    "usage": usage,
                },
            )
        submissions.append(json)
        assert json["exam_questions"] == ["Q"]
        return httpx.Response(
            202,
            json={
                "job_id": remote,
                "status": "queued",
                "created_at": "2026-01-01T00:00:00Z",
            },
        )

    monkeypatch.setattr(agent.httpx, "request", mock)

    def state():
        return client.get("/api/state").json()

    prev = state().get("document")
    r = client.post(
        "/api/materials",
        files={"notes": ("n.md", b"source"), "questions": ("q.txt", b"Q")},
        data={"replace": prev, "abandon": True} if prev else {},
    )
    assert r.status_code == 200, r.text
    d = r.json()["document"]

    def act(action, key=None, status=200, **body):
        r = client.post(
            "/api/action",
            json=dict(document=d, action=action, **body),
            headers={"Idempotency-Key": str(key or uuid.uuid4())},
        )
        assert r.status_code == status, r.text

    act("generate")
    act("generate", status=409)
    with connect() as db:
        agent.poll(
            db,
            db.execute(
                "select * from generation_job where document_id=%s", (d,)
            ).fetchone(),
        )
    (c,) = state()["pending"]
    cid = c["id"]
    if scenario == "partial":
        assert state()["job"]["details"]["rejected"] == 2
        act("regenerate", card=cid)
        with connect() as db:
            agent.poll(
                db,
                db.execute(
                    "select * from generation_job where document_id=%s and target is not null",
                    (d,),
                ).fetchone(),
            )
        assert state()["job"]["status"] == "completed"
        assert state()["deck_status"] == "partial"
    act("edit", card=cid, answer="reference", question="Q?", confirm=True)
    act("accept", card=cid)
    if scenario == "partial":
        act("start", status=409)
    act("start", confirm=scenario == "partial")
    act("pause", card=cid)
    assert state()["session"]["paused"]
    act("resume", card=cid)
    assert "reference_answer" not in state()["session"]
    act("answer", card=cid, answer="text")
    a = state()["session"]["attempt"]
    assert bool(a["evaluation"]) == (scenario != "timeout")
    args = {"card": cid, "attempt": a["id"]}
    if scenario == "dispute":
        act("dispute", **args)
    if scenario not in ("ai", "partial"):
        act("next", status=422, **args)
        args["grade"] = "correct"
    key = uuid.uuid4()
    act("next", key, **args)
    act("next", key, **args)
    act("generate", key, status=409)
    prog = state()["progress"]
    assert (
        prog["north_star"] == 1 and prog["percent"] == 100 and len(prog["history"]) == 1
    )
    with connect() as db:
        assert (
            db.execute(
                "select repetitions from review_schedule where card_id=%s", (cid,)
            ).fetchone()["repetitions"]
            == 1
        )


def test_demo(client, monkeypatch):
    monkeypatch.setattr(main, "DEMO", True)
    assert client.get("/api/state").json()["demo"]
    assert (
        client.post("/api/materials", files={"notes": ("abc.txt", b"abc")}).status_code
        == 403
    )
    assert client.post("/api/materials").status_code == 200
    assert client.get("/api/state").json()["notes"] == "demo.md"
    client.cookies.clear()
    assert "document" not in client.get("/api/state").json()
    assert (
        client.post("/api/materials", headers={"Origin": "https://other"}).status_code
        == 403
    )
