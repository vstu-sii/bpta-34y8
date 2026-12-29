"""Reserve worst-case inference per UTC admission day, independently of UI writes."""

import os
import re

from fastapi import HTTPException

from backend.models.db import connect
from backend.observability import event


def reserve(owner, calls, *, grading=False):
    cost = 8192 * 2 * calls
    cap = int(os.getenv("DAILY_TOKENS", "1000000"))
    maximum = int(os.getenv("DAILY_REQUESTS", "100"))
    with connect() as db:
        day = db.execute("select (now() at time zone 'UTC')::date as day").fetchone()[
            "day"
        ]
        db.execute(
            "insert into daily_ai(owner,day) values(%s,%s) on conflict do nothing",
            (owner, day),
        )
        row = db.execute(
            "select * from daily_ai where owner=%s and day=%s for update", (owner, day)
        ).fetchone()
        cheap = grading and (row["tokens"] * 5 >= cap * 4 or row["tokens"] + cost > cap)
        charge = 0 if cheap else cost
        if row["requests"] >= maximum or (charge and row["tokens"] + charge > cap):
            event("limit")
            raise HTTPException(429, "Дневной лимит AI. Повторите после 00:00 UTC.")
        db.execute(
            "update daily_ai set requests=requests+1,tokens=tokens+%s where owner=%s and day=%s",
            (charge, owner, day),
        )
    event("reserved", charge)
    if cheap:
        event("fallback")
    return cheap


def lexical(body):
    def terms(text):
        return set(re.findall(r"\w+", text.casefold()))

    ref = terms(body["reference_answer"])
    answer = terms(body["student_answer"])
    overlap = len(ref & answer) / max(1, len(ref))
    return {
        "status": "partially_correct" if overlap else "incorrect",
        "explanation": f"Экономный режим. Совпадение слов с эталоном {overlap:.0%}. Сверьте смысл и оцените ответ самостоятельно.",
        "confidence": 0.0,
        "requires_self_check": True,
        "matched_points": [],
        "missing_points": [],
        "factual_errors": [],
        "usage": {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
        },
    }
