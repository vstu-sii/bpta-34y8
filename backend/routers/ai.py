"""Private AI service. One uvicorn worker owns the bounded queue and snapshots."""

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from jsonschema import ValidationError
from pydantic import RootModel

from backend.observability import event
from ml import tracing
from ml.models import baseline
from ml.models.runtime import (
    CONTRACT,
    MODEL,
    Invalid,
    Run,
    Unavailable,
    ready,
    validate,
)

router = APIRouter(prefix="/ai/v1")
tasks = set()


class Payload(RootModel[dict]):
    """Format checks and nested constraints come from the versioned YAML."""


def problem(status, detail):
    return JSONResponse(
        validate(
            "Problem",
            {
                "type": "about:blank",
                "title": "AI",
                "detail": detail,
                "status": status,
                "request_id": str(uuid4()),
            },
        ),
        status,
        media_type="application/problem+json",
    )


def save(job):
    path = tracing.STORE / (job["job_id"] + ".json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(validate("GenerationJob", job), ensure_ascii=False), encoding="utf8"
    )
    tmp.replace(path)


def interrupt(job):
    job["status"] = "partial" if job["cards"] else "failed"
    save(job)


@asynccontextmanager
async def lifespan(app):
    tracing.STORE.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path in tracing.STORE.glob("*.json"):
        job = validate("GenerationJob", json.loads(path.read_text(encoding="utf8")))
        if job["status"] in ("running", "queued"):
            interrupt(job)
    yield
    for task in list(tasks):
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    tracing.flush()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def authorize(req: Request, call_next):
    if req.url.path.startswith("/ai/"):
        secret = os.getenv("SERVICE_TOKEN", "")
        if not secret or not secrets.compare_digest(
            req.headers.get("authorization", "").encode(), ("Bearer " + secret).encode()
        ):
            event("guard", service="agent", reason="authorization")
            return problem(401, "Unauthorized")
    return await call_next(req)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready")
async def readiness():
    try:
        if os.getenv("SERVICE_TOKEN") and await ready():
            return {"model": MODEL}
    except httpx.HTTPError:
        pass
    return problem(503, "Model unavailable")


async def payload(req, kind):
    raw = bytearray()
    async for part in req.stream():
        raw.extend(part)
        if len(raw) > 5_000_000:
            raise Invalid()
    data = Payload.model_validate_json(raw).root
    if "\\u0000" in json.dumps(data):
        raise ValueError()
    return validate(kind, data)


async def run_job(run, data, job):
    job["status"] = "running"
    save(job)
    try:
        await baseline.generate(run, data, job, save)
    finally:
        if job["status"] == "running":
            interrupt(job)


@router.post("/card-generation-jobs", status_code=202)
async def create(req: Request):
    try:
        data = await payload(req, "CreateGenerationJobRequest")
    except Invalid:
        return problem(413, "Request too large")
    except ValidationError as e:
        return problem(
            413
            if e.validator in ("maxLength", "maxItems") and "chunks" in e.path
            else 400,
            "Invalid request",
        )
    except ValueError:
        return problem(400, "Invalid JSON")
    if len(tasks) >= 4:
        return problem(429, "Busy")
    jid = str(uuid4())
    run = Run(jid, job_id=jid, requested_version=data["prompt_version"])
    job = {
        "job_id": jid,
        "document_id": data["document_id"],
        "status": "queued",
        "model": MODEL,
        "fallback_used": False,
        "total_chunks": len(data["chunks"]),
        "completed_chunks": 0,
        "cards": [],
        "chunk_errors": [],
        "usage": run.usage(),
    }
    save(job)
    task = asyncio.create_task(run_job(run, data, job))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return validate(
        "JobAccepted",
        {
            "job_id": jid,
            "status": "queued",
            "created_at": datetime.now(UTC).isoformat(),
        },
    )


@router.get("/card-generation-jobs/{job_id}")
async def poll(job_id: str):
    try:
        path = tracing.STORE / (str(UUID(job_id)) + ".json")
        return validate("GenerationJob", json.loads(path.read_text(encoding="utf8")))
    except (ValueError, FileNotFoundError):
        return problem(404, "Unknown job")


@router.post("/answers/evaluate")
async def grade(req: Request):
    try:
        data = await payload(req, "EvaluateAnswerRequest")
    except (Invalid, ValidationError, ValueError):
        return problem(400, "Invalid evaluation")
    attempt = req.headers.get("X-Attempt-ID")
    try:
        run = Run(
            card_id=data["card_id"], attempt_id=str(UUID(attempt)) if attempt else None
        )
    except ValueError:
        return problem(400, "Invalid attempt ID")
    try:
        async with asyncio.timeout(165):
            return await baseline.evaluate(run, data)
    except (Invalid, Unavailable, ValidationError, TimeoutError, ValueError):
        return problem(503, "Evaluation unavailable. Self-check required.")


@router.post("/cards/repair")
async def repair(req: Request):
    try:
        data = await payload(req, "RepairCardRequest")
    except (Invalid, ValidationError, ValueError):
        return problem(400, "Invalid repair")
    result = await baseline.repair(Run(chunk_id=data["source_chunk"]["chunk_id"]), data)
    return JSONResponse(result, 200 if result["status"] == "repaired" else 422)


app.include_router(router)
app.openapi = lambda: CONTRACT
