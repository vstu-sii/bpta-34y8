from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

import fsrs
import httpx
from psycopg.types.json import Jsonb

from backend import agent
from backend.materials import require

ratings = {
    "incorrect": fsrs.Rating.Again,
    "partially_correct": fsrs.Rating.Hard,
    "correct": fsrs.Rating.Good,
}
scheduler = fsrs.Scheduler(enable_fuzzing=False, desired_retention=0.90)


def snapshot(db, d):
    cards = db.execute(
        """select c.id,question,next_due_at,
 (select result from review where card_id=c.id order by created_at desc limit 1) as last,
 exists(select from review where card_id=c.id and result='correct') as closed
 from card c join review_schedule on card_id=c.id where document_id=%s and status='accepted'
 order by (coalesce((select result from review where card_id=c.id order by created_at desc limit 1),'')='disputed') desc,next_due_at,c.id""",
        (d["id"],),
    ).fetchall()
    sessions = db.execute(
        """select id,queue,pos,cycle,finished,seconds+coalesce(extract(epoch from now()-resumed),0) elapsed,resumed is null paused from study_session where document_id=%s order by cycle""",
        (d["id"],),
    ).fetchall()
    s = sessions[-1] if sessions and not sessions[-1]["finished"] else None
    now = datetime.now(UTC)
    due = [c["id"] for c in cards if c["next_due_at"] <= now]
    # Under all-Good simulation each unclosed card matters only on its first appearance.
    remaining = set(s["queue"][s["pos"] :]) if s else set()
    times = {
        max(now, c["next_due_at"])
        for c in cards
        if not c["closed"] and c["id"] not in remaining
    }
    estimate = len(times) + int(bool(s and any(not c["closed"] for c in cards)))
    for c in cards:
        c.pop("next_due_at")
    closed = sum(c["closed"] for c in cards)
    percent = int(
        (Decimal(100 * closed) / max(len(cards), 1)).quantize(
            Decimal(1), rounding=ROUND_HALF_UP
        )
    )
    history = db.execute(
        """select r.id as attempt,question,result,assessed_by,cycle,r.created_at,disputed,model_result,dispute_feedback
        from review r join card c on c.id=r.card_id where document_id=%s order by r.created_at desc""",
        (d["id"],),
    ).fetchall()
    return (
        {
            "cards": cards,
            "due": len(due),
            "percent": percent,
            "history": history,
            "cycles": len(sessions) - int(bool(s)),
            "seconds": sum(float(x["elapsed"]) for x in sessions),
            "north_star": d["north_star"],
            "forecast": None
            if not d["frozen_size"]
            else (">30" if estimate > 30 else estimate),
        },
        s,
        due,
    )


def current(db, s):
    cid = s["queue"][s["pos"]]
    card = db.execute(
        "select id,question,reference_answer,source_quote from card where id=%s", (cid,)
    ).fetchone()
    a = db.execute(
        "select * from attempt where session_id=%s and card_id=%s", (s["id"], cid)
    ).fetchone()
    if a:
        e = a["evaluation"]
        a["mandatory"] = not a["disputed"] and (
            not e or e["confidence"] < 0.70 or e["requires_self_check"]
        )
    else:
        card.pop("reference_answer")
        card.pop("source_quote")
    return dict(
        **card, attempt=a, paused=s["paused"], pos=s["pos"], total=len(s["queue"])
    )


def act(db, d, s, progress, due, p, mode):
    if p.action == "start":
        require(not s and due, "Сейчас нет карточек для повторения.")
        db.execute(
            "update document set frozen_size=coalesce(frozen_size,%s) where id=%s",
            (len(progress["cards"]), d),
        )
        db.execute(
            "insert into study_session(document_id,cycle,queue) values(%s,%s,%s)",
            (d, progress["cycles"] + 1, due),
        )
        return
    require(s)
    c = current(db, s)
    require(c["id"] == p.card)
    a = c["attempt"]
    if p.action == "resume":
        db.execute(
            "update study_session set resumed=coalesce(resumed,now()) where id=%s",
            (s["id"],),
        )
        return
    require(not s["paused"])
    if p.action == "pause":
        db.execute(
            "update study_session set seconds=seconds+extract(epoch from now()-resumed),resumed=null where id=%s",
            (s["id"],),
        )
        return
    if p.action == "answer":
        require(
            not a and 1 <= len(p.answer.strip()) <= 3000,
            "Введите ответ до 3000 символов.",
            422,
        )
        db.execute(
            "insert into attempt(session_id,card_id,answer) values(%s,%s,%s)",
            (s["id"], p.card, p.answer.strip()),
        )
        c = current(db, s)
        a = c["attempt"]
    else:
        require(a and p.attempt == a["id"])
    if p.action in ("answer", "retry"):
        require(not a["evaluation"] and not a["disputed"])
        body = {
            "card_id": str(p.card),
            "question": c["question"],
            "reference_answer": c["reference_answer"],
            "source_fragment": c["source_quote"],
            "student_answer": a["answer"],
        }
        from backend import limits
        from backend.observability import event

        owner = db.execute(
            "select student_id from document where id=%s", (d,)
        ).fetchone()["student_id"]
        try:
            cheap = limits.reserve(owner, 2, grading=True)
            e = (
                limits.lexical(body)
                if cheap
                else agent.call(
                    mode,
                    "answers/evaluate",
                    "AnswerEvaluation",
                    body,
                    attempt_id=a["id"],
                )
            )
        except (ValueError, httpx.HTTPError, KeyError):
            event("error", attempt_id=a["id"])
            return
        event("tokens", e["usage"]["total_tokens"], attempt_id=a["id"])
        db.execute("update attempt set evaluation=%s where id=%s", (Jsonb(e), a["id"]))
        return
    if p.action == "dispute":
        require(a["evaluation"] and not a["mandatory"] and not a["disputed"])
        db.execute("update attempt set disputed=true where id=%s", (a["id"],))
        db.execute(
            "insert into quality_event values(gen_random_uuid(),%s,'grade_disputed',%s,now())",
            (d, Jsonb({"attempt": str(a["id"])})),
        )
        return
    require(p.action == "next")
    e = a["evaluation"] or {}
    require(p.feedback is None or a["disputed"], code=422)
    if a["mandatory"]:
        require(p.grade in ratings, "Выберите самооценку.", 422)
    else:
        require(not p.grade)
    if a["disputed"]:
        result, source, rating = "disputed", "system", fsrs.Rating.Again
    else:
        result = p.grade or e["status"]
        source = "student" if p.grade else "model"
        rating = ratings[result]
    state = db.execute(
        "select state from review_schedule where card_id=%s", (p.card,)
    ).fetchone()["state"]
    new, _ = scheduler.review_card(
        fsrs.Card.from_dict(state) if state else fsrs.Card(), rating
    )
    db.execute(
        """insert into review(id,card_id,answer,result,assessed_by,model_result,model_confidence,requires_self_check,disputed,rating,cycle,dispute_feedback)
 values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            a["id"],
            p.card,
            a["answer"],
            result,
            source,
            e.get("status"),
            e.get("confidence"),
            e.get("requires_self_check", False),
            a["disputed"],
            int(rating),
            s["cycle"],
            p.feedback,
        ),
    )
    db.execute(
        "update review_schedule set state=%s,next_due_at=%s,repetitions=repetitions+1,interval_days=%s where card_id=%s",
        (Jsonb(new.to_dict()), new.due, (new.due - new.last_review).days, p.card),
    )
    if s["pos"] + 1 < len(s["queue"]):
        db.execute("update study_session set pos=pos+1 where id=%s", (s["id"],))
    else:
        db.execute(
            "update study_session set pos=pos+1,finished=now(),seconds=seconds+extract(epoch from now()-resumed),resumed=null where id=%s",
            (s["id"],),
        )
        if all(
            x["closed"] or (x["id"] == p.card and result == "correct")
            for x in progress["cards"]
        ):
            db.execute(
                "update document set north_star=coalesce(north_star,%s) where id=%s",
                (s["cycle"], d),
            )
