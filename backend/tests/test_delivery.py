import os
import uuid

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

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
    url = os.environ["TEST_DATABASE_URL"]
    if conninfo_to_dict(url).get("dbname") != "bpta_test":
        pytest.fail("Only a disposable bpta_test database is allowed")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("SERVICE_TOKEN", "test")
    monkeypatch.setattr(main, "DEMO", False)
    monkeypatch.setattr(main, "ORIGIN", "https://testserver")
    migrate()
    migrate()
    return TestClient(main.app, base_url=main.ORIGIN, headers={"Origin": main.ORIGIN})


@pytest.mark.parametrize(
    "scenario",
    [
        "dispute",
        "dispute_feedback",
        "queue",
        "timeout",
        "ai",
        "low",
        "partial",
        "cheap",
    ],
)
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
                    else [c, dict(c, question="Q2")]
                    if scenario == "queue"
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
    cards = state()["pending"]
    if scenario == "queue":
        assert len(cards) == 2
        for item in cards:
            act("accept", card=item["id"])
        act("start")
        first = state()["session"]["id"]
        act("answer", card=first, answer="one")
        attempt = state()["session"]["attempt"]["id"]
        act("dispute", card=first, attempt=attempt)
        act("next", card=first, attempt=attempt)
        second = state()["session"]["id"]
        assert first != second and state()["session"]["pos"] == 1
        with connect() as db:
            db.execute(
                "update review_schedule set next_due_at=now() where card_id=%s",
                (first,),
            )
        act("answer", card=second, answer="two")
        act("next", card=second, attempt=state()["session"]["attempt"]["id"])
        assert state()["session"] is None
        assert state()["progress"]["percent"] == 50
        with connect() as db:
            db.execute(
                "update review_schedule set next_due_at=now()-interval '1 hour' where card_id=%s",
                (second,),
            )
        act("start")
        assert state()["session"]["total"] == 2
        assert state()["session"]["id"] == first
        return
    (c,) = cards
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
    if scenario == "cheap":
        monkeypatch.setenv("DAILY_TOKENS", "0")
    answer_key = uuid.uuid4()
    act("answer", answer_key, card=cid, answer="text")
    act("answer", answer_key, card=cid, answer="text")
    a = state()["session"]["attempt"]
    if scenario == "cheap":
        assert a["mandatory"] and a["evaluation"]["usage"]["total_tokens"] == 0
    assert bool(a["evaluation"]) == (scenario != "timeout")
    args = {"card": cid, "attempt": a["id"]}
    if scenario.startswith("dispute"):
        key = uuid.uuid4()
        act("dispute", key, **args)
        act("dispute", key, **args)
        act("dispute", status=409, **args)
        act("next", status=409, grade="correct", **args)
        pending = state()
        assert pending["session"]["reference_answer"] == "reference"
        assert pending["session"]["attempt"]["disputed"]
        assert not pending["session"]["attempt"]["mandatory"]
        assert not pending["progress"]["history"]
        with connect() as db:
            assert (
                db.execute(
                    "select repetitions from review_schedule where card_id=%s", (cid,)
                ).fetchone()["repetitions"]
                == 0
            )
            assert (
                db.execute(
                    "select count(*) n from quality_event where document_id=%s and event_type='grade_disputed'",
                    (d,),
                ).fetchone()["n"]
                == 1
            )
        feedback = "knew" if scenario == "dispute_feedback" else None
        key = uuid.uuid4()
        act("next", key, feedback=feedback, **args)
        act("next", key, feedback=feedback, **args)
        prog = state()["progress"]
        assert prog["percent"] == 0 and prog["north_star"] is None
        assert prog["cycles"] == 1 and prog["due"] == 0
        assert prog["cards"][0]["last"] == "disputed"
        (row,) = prog["history"]
        assert row["model_result"] == "correct" and row["result"] == "disputed"
        assert row["dispute_feedback"] == feedback and row["assessed_by"] == "system"
        act("start", status=409)
        with connect() as db:
            record = db.execute(
                "select rating,repetitions,state from review join review_schedule using(card_id) where card_id=%s",
                (cid,),
            ).fetchone()
            assert record["rating"] == 1 and record["repetitions"] == 1
            assert record["state"]["step"] == 0
            # Move only the test clock boundary, never call FSRS twice for the same attempt.
            db.execute(
                "update review_schedule set next_due_at=now() where card_id=%s", (cid,)
            )
        act("start")
        assert state()["session"]["id"] == cid and not state()["session"]["attempt"]
        act("next", status=409, **args)
        act("answer", card=cid, answer="new answer")
        args["attempt"] = state()["session"]["attempt"]["id"]
        assert args["attempt"] != a["id"]
    if scenario in ("timeout", "low", "cheap"):
        act("dispute", status=409, **args)
        act("next", status=422, **args)
        args["grade"] = "correct"
    key = uuid.uuid4()
    act("next", key, **args)
    act("next", key, **args)
    act("generate", key, status=409)
    prog = state()["progress"]
    count = 2 if scenario.startswith("dispute") else 1
    assert prog["north_star"] == count and prog["percent"] == 100
    assert len(prog["history"]) == count and prog["cycles"] == count
    with connect() as db:
        assert (
            db.execute(
                "select repetitions from review_schedule where card_id=%s", (cid,)
            ).fetchone()["repetitions"]
            == count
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


def test_daily(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from backend import guards, limits
    from backend.observability import counts

    owner = uuid.uuid4()
    monkeypatch.setenv("DAILY_TOKENS", "32768")
    monkeypatch.setenv("DAILY_REQUESTS", "3")

    def submit(_):
        try:
            limits.reserve(owner, 1)
            return 200
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(submit, range(4))) == [200, 200, 429, 429]
    assert limits.reserve(owner, 2, grading=True)
    assert submit(0) == 429
    assert not limits.reserve(uuid.uuid4(), 1)
    assert counts["limit"] >= 3
    result = limits.lexical({"student_answer": "abc", "reference_answer": "abc"})
    assert agent.valid("AnswerEvaluation", result) and result["requires_self_check"]
    with pytest.raises(ValueError):
        guards.inference("local", "../action", "JobAccepted")
    with pytest.raises(HTTPException):
        guards.authorize(
            {"id": owner},
            {"id": 1, "student_id": uuid.uuid4()},
            SimpleNamespace(document=1, action="delete"),
        )
    with pytest.raises(ValueError):
        main.Command(action="accept", admin=True)
