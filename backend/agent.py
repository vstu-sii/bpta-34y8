import logging
import os
from pathlib import Path

import httpx
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from psycopg.types.json import Jsonb

from backend import guards, limits
from backend.materials import normalize, require
from backend.models.db import connect
from backend.observability import event

contract = yaml.safe_load(Path("api/openapi.yaml").read_text("utf8"))


def valid(kind, value):
    schema = {
        "components": contract["components"],
        "$ref": "#/components/schemas/" + kind,
    }
    return Draft202012Validator(schema, format_checker=FormatChecker()).is_valid(value)


def call(mode, path, kind, body=None, *, attempt_id=None):
    guards.inference(mode, path, kind)
    host = "ai-service-local"
    token = os.environ["SERVICE_TOKEN"]
    if not token:
        raise ValueError()
    headers = {"Authorization": "Bearer " + token}
    if attempt_id:
        headers["X-Attempt-ID"] = str(attempt_id)
    r = httpx.request(
        "GET" if body is None else "POST",
        f"http://{host}:8000/ai/v1/" + path,
        json=body,
        headers=headers,
        timeout=180 if kind == "AnswerEvaluation" else 30,
        trust_env=False,
    )
    if r.status_code != (202 if kind == "JobAccepted" else 200):
        raise ValueError()
    if b"\\u0000" in r.content:
        raise ValueError()
    result = r.json()
    if (
        kind == "GenerationJob"
        and isinstance(result, dict)
        and isinstance(result.get("cards"), list)
    ):
        cards = result.pop("cards")
        result["cards"] = []
        if not valid(kind, result):
            event("guard", reason="invalid_job")
            raise ValueError()
        result["cards"] = [c for c in cards if valid("Card", c)]
        result["invalid_count"] = len(cards) - len(result["cards"])
        if result["invalid_count"]:
            event("guard", result["invalid_count"], reason="invalid_card")
        return result
    if not valid(kind, result):
        event("guard", reason="invalid_response")
        raise ValueError()
    return result


def supported(c, chunk):
    return (
        chunk
        and c["source_locator"] == chunk["source_locator"]
        and c["source_page"] == chunk["source_page"]
        and c["source_fragment"].strip()
        and c["source_fragment"] in chunk["text"]
        and normalize(c["question"])
        and c["answer"].strip()
        and (
            not c["formula"]
            or (
                c["formula"].strip()
                and c["formula"] in chunk["text"]
                and all(
                    v.strip() and v.split()[0] in chunk["text"] for v in c["variables"]
                )
            )
        )
    )


def generate(db, d, mode, key, target):
    args = (d, target, target)
    chunks = db.execute(
        """select sequence_no chunk_id,source_locator,page_number source_page,content as text
 from source_chunk where document_id=%s and (%s::uuid is null or id=(select source_chunk_id from card where id=%s and status='draft')) order by sequence_no""",
        args,
    ).fetchall()
    require(chunks)
    qs = (
        db.execute(
            "select question from card where document_id=%s and id=%s and status='draft'",
            (d, target),
        )
        if target
        else db.execute(
            "select question from exam_question where document_id=%s order by ordinal",
            (d,),
        )
    )
    body = {
        "document_id": str(d),
        "chunks": chunks,
        "exam_questions": [q["question"] for q in qs],
        "prompt_version": "cards-v4",
        "requested_types": ["short_qa", "summary", "formula"],
    }
    require(
        valid("CreateGenerationJobRequest", body),
        "Материал не соответствует контракту AI.",
        422,
    )
    owner = db.execute("select student_id from document where id=%s", (d,)).fetchone()[
        "student_id"
    ]
    limits.reserve(owner, len(chunks) * max(1, len(body["exam_questions"])))
    try:
        remote = call(mode, "card-generation-jobs", "JobAccepted", body)["job_id"]
        event("submitted", job_id=remote)
    except (httpx.HTTPError, ValueError, KeyError):
        event("error", operation="submit")
        remote = None
    db.execute(
        """insert into generation_job(id,document_id,idempotency_key,remote_id,target,mode,status,details)
 values(gen_random_uuid(),%s,%s,%s,%s,%s,%s,%s)""",
        (
            d,
            str(key),
            remote,
            target,
            mode,
            "queued" if remote else "failed",
            Jsonb({"total_chunks": len(chunks), "completed_chunks": 0}),
        ),
    )


def ingest(db, j, r):
    d, target = j["document_id"], j["target"]
    chunks = {
        x["chunk_id"]: x
        for x in db.execute(
            """select id, sequence_no chunk_id, source_locator,page_number source_page,content as text from source_chunk where document_id=%s""",
            (d,),
        )
    }
    old = db.execute(
        "select source_chunk_id from card where id=%s and document_id=%s and status='draft'",
        (target, d),
    ).fetchone()
    questions = {
        x["normalized"]
        for x in db.execute(
            "select normalized from card where document_id=%s and id is distinct from %s",
            (d, target),
        )
    }
    counts = {}
    saved = 0
    bad = r.pop("invalid_count", 0)
    for c in r.pop("cards"):
        n = c["chunk_id"]
        ch = chunks.get(n)
        counts[n] = counts.get(n, 0) + 1
        if (
            counts[n] > 6
            or not supported(c, ch)
            or (target and (not old or old["source_chunk_id"] != ch["id"]))
        ):
            event("guard", reason="unsupported_card")
            bad += 1
            continue
        norm = normalize(c["question"])
        if norm in questions:
            continue
        questions.add(norm)
        values = (
            j["id"],
            c["card_type"],
            c["formula"],
            Jsonb(c["variables"]),
            c["question"],
            norm,
            c["answer"],
            c["source_fragment"],
        )
        if target:
            db.execute(
                """update card set generation_job_id=%s,card_type=%s,formula=%s,variables=%s,question=%s,normalized=%s,reference_answer=%s,source_quote=%s where id=%s""",
                (*values, target),
            )
            saved += 1
            break
        db.execute(
            """insert into card(generation_job_id,card_type,formula,variables,question,normalized,reference_answer,source_quote,id,document_id,source_chunk_id) values(%s,%s,%s,%s,%s,%s,%s,%s,gen_random_uuid(),%s,%s)""",
            (*values, d, ch["id"]),
        )
        saved += 1
    r.update(saved=saved, rejected=bad)
    if target and not saved:
        r["status"] = "failed"
    elif bad or r["chunk_errors"]:
        r["status"] = "partial"


def poll(db, j):
    try:
        r = call(
            j["mode"], "card-generation-jobs/" + str(j["remote_id"]), "GenerationJob"
        )
        if (
            r["document_id"] != str(j["document_id"])
            or r["job_id"] != str(j["remote_id"])
            or r["total_chunks"] != j["details"]["total_chunks"]
            or r["completed_chunks"] > r["total_chunks"]
        ):
            raise ValueError()
    except (ValueError, httpx.HTTPError, KeyError):
        db.execute(
            """update generation_job set failures=failures+1,status=case when failures>=2 then 'failed' else status end where id=%s""",
            (j["id"],),
        )
        return
    if r["status"] in ("completed", "partial"):
        ingest(db, j, r)
    if r["status"] not in ("queued", "running"):
        event("tokens", r["usage"]["total_tokens"], job_id=j["remote_id"])
    r.pop("cards", None)
    r.pop("invalid_count", None)
    db.execute(
        "update generation_job set status=%s,details=%s,updated_at=now(),failures=0 where id=%s",
        (r["status"], Jsonb(r), j["id"]),
    )


def worker(stop, demo):
    while not stop.wait(2):
        try:
            with connect() as db:
                if demo:
                    db.execute(
                        "delete from student where created_at<now()-interval '24 hours'"
                    )
                    db.execute(
                        "delete from traffic where stamp<now()-interval '1 hour'"
                    )
                ids = db.execute(
                    "select id from generation_job where status in ('queued','running')"
                ).fetchall()
            for row in ids:
                with connect() as db:
                    j = db.execute(
                        "select * from generation_job where id=%s and status in ('queued','running') for update skip locked",
                        (row["id"],),
                    ).fetchone()
                    if j:
                        poll(db, j)
        except Exception as exc:  # noqa: BLE001 - keep the poller alive across independent jobs
            logging.getLogger(__name__).warning(
                "Polling interrupted: %s", type(exc).__name__
            )
