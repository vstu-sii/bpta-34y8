import hashlib
import os
import threading
import uuid
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated, Literal
from urllib.parse import urlsplit

import fsrs
from fastapi import FastAPI, Form, Header, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from backend import agent, guards, observability, study
from backend.materials import normalize, parse, require
from backend.models.db import connect, migrate

DEMO = os.getenv("APP_MODE") == "demo"
ORIGIN = os.getenv("PUBLIC_ORIGIN", "http://localhost:8080")
QUESTION = "Что такое RAG?"
ANSWER = "RAG дополняет контекст модели найденными сведениями."
OPTIONS = [ANSWER, "Модель использует сведения.", "Не знаю"]


@asynccontextmanager
async def lifespan(app):
    migrate()
    metrics = observability.serve()
    stop = threading.Event()
    thread = threading.Thread(target=agent.worker, args=(stop, DEMO), daemon=True)
    thread.start()
    yield
    stop.set()
    if metrics:
        metrics.shutdown()
        metrics.server_close()
    thread.join(3)


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def protect(req: Request, call_next):
    observability.event("http")
    if req.url.path != "/health":
        if req.headers.get("host") != urlsplit(ORIGIN).netloc or (
            req.method != "GET" and req.headers.get("origin") != ORIGIN
        ):
            observability.event("guard")
            return JSONResponse({"detail": "Недопустимый источник."}, 403)
        if int(req.headers.get("content-length", "0")) > 10600000:
            return JSONResponse({"detail": "Файл слишком большой."}, 413)
    res = await call_next(req)
    if res.status_code >= 400:
        observability.event("error", status=res.status_code)
    res.headers["Cache-Control"] = "no-store"
    return res


@app.get("/health")
def health():
    with connect() as db:
        db.execute("select 1")
    return {"status": "ok"}


@contextmanager
def context(req, res, job=False):
    with connect() as db:
        subject = "local"
        if DEMO:
            subject = req.cookies.get("context", "")
            if len(subject) != 32 or any(
                ch not in "0123456789abcdef" for ch in subject
            ):
                subject = ""
            ip = req.headers.get("x-real-ip", req.client.host)
            db.execute("select pg_advisory_xact_lock(3410)")
            if not db.execute(
                "select id from student where external_subject=%s and created_at>now()-interval '24 hours'",
                (subject,),
            ).fetchone():
                require(req.method == "GET", "Обновите демо.", 403)
                subject = os.urandom(16).hex()
                res.set_cookie(
                    "context",
                    subject,
                    86400,
                    secure=True,
                    httponly=True,
                    samesite="strict",
                )
            usage = db.execute(
                """select count(*) total,count(*) filter(where ip=%s and stamp>now()-interval '1 minute') recent,
    count(*) filter(where job and (ip=%s or subject=%s)) jobs from traffic where stamp>now()-interval '1 hour'""",
                (ip, ip, subject),
            ).fetchone()
            require(
                usage["total"] < int(os.getenv("BUDGET", "5000"))
                and usage["recent"] < int(os.getenv("RATE", "90"))
                and (
                    not job
                    or (
                        usage["jobs"] < 10
                        and db.execute(
                            "select count(*) n from generation_job where status in ('queued','running')"
                        ).fetchone()["n"]
                        < 2
                    )
                ),
                "Лимит запросов. Повторите позже.",
                429,
            )
            db.execute(
                "insert into traffic(subject,ip,job) values(%s,%s,%s)",
                (subject, ip, job),
            )
            if not job:
                db.commit()
        db.execute(
            "insert into student(id,external_subject) values(gen_random_uuid(),%s) on conflict do nothing",
            (subject,),
        )
        user = db.execute(
            "select * from student where external_subject=%s for update", (subject,)
        ).fetchone()
        d = db.execute(
            "select * from document where student_id=%s order by created_at desc limit 1",
            (user["id"],),
        ).fetchone()
        yield db, user, d


def deck_status(db, d):
    job = db.execute(
        "select status from generation_job where document_id=%s and target is null order by created_at desc limit 1",
        (d,),
    ).fetchone()
    return job["status"] if job else None


def latest(db, d):
    return db.execute(
        "select status,details,target from generation_job where document_id=%s order by created_at desc limit 1",
        (d,),
    ).fetchone()


def busy(j):
    return j and j["status"] in ("queued", "running")


@app.post("/api/materials")
def upload(
    req: Request,
    res: Response,
    notes: UploadFile | None = None,
    questions: UploadFile | None = None,
    replace: Annotated[uuid.UUID | None, Form()] = None,
    abandon: bool = Form(False),
):
    if DEMO:
        require(not notes and not questions, "Только демо-набор.", 403)
        name, qname = "demo.md", "questions.txt"
        data, qdata = ANSWER.encode(), QUESTION.encode()
    else:
        require(notes and questions, "Выберите оба файла.", 422)
        name, qname = notes.filename, questions.filename
        data, qdata = notes.file.read(10485761), questions.file.read(65537)
    source, qs, chunks = parse(name, data, qname, qdata)
    with context(req, res) as (db, u, d):
        if d:
            require(not busy(latest(db, d["id"])))
            prog, s, _ = study.snapshot(db, d)
            require(
                replace == d["id"] and (not s or abandon),
                "Подтвердите замену набора и сброс сессии.",
            )
            if d["frozen_size"]:
                types = [
                    x["card_type"]
                    for x in db.execute(
                        "select card_type from card where document_id=%s and status='accepted'",
                        (d["id"],),
                    )
                ]
                summary = {
                    "n": d["frozen_size"],
                    "source": d["title"],
                    "types": types,
                    "mode": "local",
                    "ns": d["north_star"],
                    "seconds": prog["seconds"],
                    "self_share": sum(
                        x["assessed_by"] == "student" for x in prog["history"]
                    )
                    / max(1, len(prog["history"])),
                }
                db.execute(
                    "insert into experiment(owner,summary) values(%s,%s)",
                    (u["id"], Jsonb(summary)),
                )
            db.execute("delete from document where id=%s", (d["id"],))
        doc = uuid.uuid4()
        db.execute(
            "insert into document(id,student_id,title,source_text,question_file) values(%s,%s,%s,%s,%s)",
            (doc, u["id"], name, source, qname),
        )
        with db.cursor() as cur:
            cur.executemany(
                "insert into exam_question values(gen_random_uuid(),%s,%s,%s)",
                [(doc, q, i) for i, q in enumerate(qs)],
            )
            cur.executemany(
                "insert into source_chunk values(gen_random_uuid(),%s,%s,%s,%s,%s,%s,%s)",
                [(doc, *x) for x in chunks],
            )
        return {"document": doc}


@app.get("/api/state")
def state(req: Request, res: Response):
    with context(req, res) as (db, _u, d):
        out = {
            "fixture": os.getenv("BPTA_TEST_RUN"),
            "mode": "local",
            "demo": DEMO,
            "options": OPTIONS if DEMO else [],
            "sample": QUESTION if DEMO else None,
        }
        if not d:
            return out
        doc = d["id"]
        prog, s, _ = study.snapshot(db, d)
        pending = db.execute(
            """select c.id,question,reference_answer,source_quote,source_locator,page_number,card_type,formula,variables from card c join source_chunk ch on ch.id=c.source_chunk_id where c.document_id=%s and status='draft' order by sequence_no,c.id""",
            (doc,),
        ).fetchall()
        qs = [
            x["question"]
            for x in db.execute(
                "select question from exam_question where document_id=%s order by ordinal",
                (doc,),
            )
        ]
        return dict(
            **out,
            document=doc,
            notes=d["title"],
            questions=d["question_file"],
            list=qs,
            frozen=bool(d["frozen_size"]),
            job=latest(db, doc),
            deck_status=deck_status(db, doc),
            pending=pending,
            progress=prog,
            session=study.current(db, s) if s else None,
        )


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "local",
        "cloud",
        "generate",
        "regenerate",
        "accept",
        "delete",
        "edit",
        "start",
        "answer",
        "dispute",
        "retry",
        "next",
        "resume",
        "pause",
    ]
    document: uuid.UUID | None = None
    card: uuid.UUID | None = None
    attempt: uuid.UUID | None = None
    answer: str = Field("", max_length=3000)
    question: str = Field("", max_length=500)
    grade: Literal["correct", "partially_correct", "incorrect"] | None = None
    feedback: Literal["knew", "unknown"] | None = None
    confirm: bool = False


def execute(db, u, d, p, key):
    a = p.action
    require(a == "next" or (p.feedback is None and p.grade is None), code=422)
    if DEMO:
        require(not p.question or (a == "edit" and p.question == QUESTION), code=403)
        require(
            not p.answer
            or (a == "edit" and p.answer == ANSWER)
            or (a == "answer" and p.answer in OPTIONS),
            code=403,
        )
    require("\x00" not in p.question + p.answer, code=422)
    doc = p.document
    j = latest(db, doc) if d else None
    require(not busy(j), "Дождитесь окончания генерации.")
    prog, s, due = study.snapshot(db, d) if d else (None, None, None)
    if a in ("local", "cloud"):
        require(
            not s and a == "local",
            "В этой версии доступна только локальная модель.",
        )
        db.execute("update student set mode=%s where id=%s", (a, u["id"]))
        return
    require(d)
    if a in ("generate", "regenerate", "accept", "delete", "edit"):
        require(not d["frozen_size"])
        if a == "generate":
            agent.generate(db, doc, u["mode"], key, None)
            return
        card = db.execute(
            "select * from card where id=%s and document_id=%s and status='draft'",
            (p.card, doc),
        ).fetchone()
        require(card)
        if a == "regenerate":
            agent.generate(db, doc, u["mode"], key, p.card)
        elif a == "edit":
            q, ans = p.question.strip(), p.answer.strip()
            require(
                q and ans and len(ans) <= 2000 and p.confirm,
                "Проверьте вопрос и ответ.",
                422,
            )
            if DEMO:
                require(q == QUESTION and ans == ANSWER, "Только демо-правка.", 403)
            if card["formula"]:
                require(
                    card["formula"] in ans
                    and all(v.split()[0] in ans for v in card["variables"]),
                    "Сохраните формулу и переменные.",
                    422,
                )
            require(
                not db.execute(
                    "select id from card where document_id=%s and id<>%s and normalized=%s",
                    (doc, p.card, normalize(q)),
                ).fetchone(),
                "Такой вопрос уже есть.",
            )
            db.execute(
                "update card set question=%s,reference_answer=%s,normalized=%s where id=%s",
                (q, ans, normalize(q), p.card),
            )
        else:
            if a == "accept":
                source = db.execute(
                    "select content from source_chunk where id=%s",
                    (card["source_chunk_id"],),
                ).fetchone()["content"]
                require(
                    card["source_quote"].strip()
                    and card["source_quote"] in source
                    and (not card["formula"] or card["formula"] in source),
                    "Invalid source quote",
                    422,
                )
            db.execute(
                "update card set status=%s where id=%s",
                ("accepted" if a == "accept" else "deleted", p.card),
            )
            if a == "accept":
                f = fsrs.Card()
                db.execute(
                    "insert into review_schedule(card_id,next_due_at,state) values(%s,%s,%s)",
                    (p.card, f.due, Jsonb(f.to_dict())),
                )
        return
    if a == "start":
        status = deck_status(db, doc)
        require(
            status in ("completed", "partial")
            and (status != "partial" or p.confirm)
            and not db.execute(
                "select id from card where document_id=%s and status='draft'", (doc,)
            ).fetchone(),
            "Завершите генерацию и приёмку.",
        )
    if DEMO and a == "answer":
        require(p.answer in OPTIONS, "Только демо-ответы.", 403)
    study.act(db, doc, s, prog, due, p, u["mode"])


@app.post("/api/action")
def action(
    req: Request,
    res: Response,
    p: Command,
    idempotency_key: Annotated[uuid.UUID, Header()],
):
    with context(req, res, p.action in ("generate", "regenerate")) as (db, u, d):
        digest = hashlib.sha256(p.model_dump_json().encode()).hexdigest()
        old = db.execute(
            "select * from receipt where owner=%s and key=%s",
            (u["id"], idempotency_key),
        ).fetchone()
        if old:
            require(old["digest"] == digest, "Ключ уже использован.")
            return old["response"]
        guards.authorize(u, d, p)
        execute(db, u, d, p, idempotency_key)
        out = {"ok": True}
        db.execute(
            "insert into receipt values(%s,%s,%s,%s)",
            (u["id"], idempotency_key, digest, Jsonb(out)),
        )
        return out
