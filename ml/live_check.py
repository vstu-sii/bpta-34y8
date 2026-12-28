"""Explicit opt-in API smoke test from inside the private AI container."""

import os
import time
from uuid import uuid4

import httpx

from ml.models.runtime import validate

CHUNK = {
    "chunk_id": 1,
    "source_locator": "§1",
    "source_page": 1,
    "text": "Сила тока — заряд, проходящий через поперечное сечение проводника за единицу времени. Закон Ома для участка цепи: I = U / R. I — сила тока (А), U — напряжение (В), R — сопротивление (Ом). При неизменном сопротивлении удвоение напряжения удваивает силу тока. При неизменном напряжении удвоение сопротивления уменьшает силу тока вдвое.",
}
QUESTIONS = {
    "short_qa": "Что такое сила тока?",
    "summary": "Как изменится сила тока при удвоении напряжения или сопротивления по отдельности?",
    "formula": "Запишите закон Ома для участка цепи и поясните обозначения.",
}


def job(client, chunk, question, types):
    res = client.post(
        "card-generation-jobs",
        json={
            "document_id": str(uuid4()),
            "chunks": [chunk],
            "exam_questions": [question],
            "prompt_version": "cards-v4",
            "requested_types": types,
        },
    )
    res.raise_for_status()
    assert res.status_code == 202
    jid = validate("JobAccepted", res.json())["job_id"]
    for _ in range(240):
        r = client.get("card-generation-jobs/" + jid)
        r.raise_for_status()
        state = validate("GenerationJob", r.json())
        if state["status"] not in ("queued", "running"):
            assert state["job_id"] == jid and state["status"] == "completed", state[
                "status"
            ]
            assert not state["chunk_errors"] and len(state["cards"]) == 1
            check_card(state["cards"][0], chunk, question, types)
            return state
        time.sleep(1)
    raise TimeoutError(jid)


def check_card(card, chunk, question, types):
    assert card["card_type"] in types and card["question"] == question
    assert card["answer"].strip() and card["source_fragment"].strip()
    assert card["source_fragment"] in chunk["text"]
    assert all(
        card[k] == chunk[k] for k in ("chunk_id", "source_page", "source_locator")
    )
    if card["card_type"] == "formula":
        assert card["formula"] in chunk["text"] and card["variables"]


def main():
    with httpx.Client(
        base_url="http://127.0.0.1:8000/ai/v1/",
        timeout=200,
        trust_env=False,
        headers={"Authorization": "Bearer " + os.environ["SERVICE_TOKEN"]},
    ) as client:
        for kind, q in QUESTIONS.items():
            state = job(client, CHUNK, q, [kind])
            print(
                kind,
                state["job_id"],
                state["status"],
                [c["card_type"] for c in state["cards"]],
                state["usage"],
                flush=True,
            )
        repair = client.post(
            "cards/repair",
            json={
                "source_chunk": CHUNK,
                "rejected_card": {
                    "question": QUESTIONS["short_qa"],
                    "answer": "",
                    "card_type": "short_qa",
                },
                "validation_errors": ["empty_answer"],
                "max_attempts": 2,
            },
        )
        repair.raise_for_status()
        fixed = validate("RepairCardResponse", repair.json())
        assert repair.status_code == 200 and fixed["status"] == "repaired"
        assert not fixed["remaining_errors"] and fixed.get("card")
        check_card(fixed["card"], CHUNK, QUESTIONS["short_qa"], ["short_qa"])
        print("repair", repair.status_code, fixed["status"], fixed["usage"], flush=True)
        ref = CHUNK["text"].split("Ом). ")[1]
        for expected, answer in zip(
            ("correct", "partially_correct", "incorrect"),
            [
                "В первом случае ток удвоится, во втором станет вдвое меньше.",
                "При удвоении напряжения ток удвоится.",
                "В обоих случаях ток не меняется.",
            ],
            strict=True,
        ):
            r = client.post(
                "answers/evaluate",
                json={
                    "question": QUESTIONS["summary"],
                    "reference_answer": ref,
                    "source_fragment": ref,
                    "card_id": str(uuid4()),
                    "student_answer": answer,
                },
            )
            r.raise_for_status()
            grade = validate("AnswerEvaluation", r.json())
            assert grade["status"] == expected, (expected, grade["status"])
            print(
                "evaluate",
                grade["status"],
                grade["requires_self_check"],
                grade["usage"],
                flush=True,
            )


if __name__ == "__main__":
    main()
