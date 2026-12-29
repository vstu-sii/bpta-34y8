"""Run against the real baseline inside the isolated agent container."""

import asyncio
import json
import sys
from uuid import uuid4

from ml.models import baseline
from ml.models.runtime import Invalid, Run, Unavailable, validate
from ml.tracing import flush


async def main():
    for line in sys.stdin:
        case = json.loads(line)
        x = case["input"]
        run = Run(case_id=case["id"])
        result = {}
        try:
            if "student_answer" in x:
                data = {
                    k: x[k]
                    for k in (
                        "question",
                        "reference_answer",
                        "source_fragment",
                        "student_answer",
                    )
                }
                data["card_id"] = str(uuid4())
                result = await baseline.evaluate(
                    run, validate("EvaluateAnswerRequest", data)
                )
            elif "rejected_card" in x:
                result = await baseline.repair(
                    run, validate("RepairCardRequest", x), indexed=False
                )
            else:
                job = {"cards": [], "chunk_errors": [], "completed_chunks": 0}
                data = {
                    "document_id": str(uuid4()),
                    "chunks": [x["source"]],
                    "exam_questions": [x["exam_question"]],
                    "prompt_version": "cards-v4" if case.get("indexed") else "cards-v3",
                }
                await baseline.generate(
                    run,
                    validate("CreateGenerationJobRequest", data),
                    job,
                    lambda j: None,
                )
                result = job
        except (Invalid, Unavailable) as e:
            result = {"status": type(e).__name__}
        print(
            json.dumps(
                {
                    "id": case["id"],
                    "events": run.events,
                    "result": result,
                    "usage": run.usage(),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
    flush()


if __name__ == "__main__":
    asyncio.run(main())
