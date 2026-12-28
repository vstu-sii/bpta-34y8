"""Run from repository root with a local Compose project. No labels enter the container."""

import csv
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/experiments"


def cases():
    rows = [
        json.loads(line)
        for line in (ROOT / "docs/quality/golden-dataset/cases.jsonl")
        .read_text(encoding="utf8")
        .splitlines()
    ]
    if os.getenv("LAB3_INDEXED") == "1":
        for i in [2, 4, 9, 18]:
            yield rows[i - 1]
        return
    for i in [1, 3, 7, 17, 11, 21, 31, 36, 35, 19, 10, 40]:
        yield rows[i - 1]
    src = rows[0]["input"]
    yield {
        "id": "repair-001",
        "input": {
            "source_chunk": src["source"],
            "rejected_card": {
                "question": src["exam_question"],
                "answer": "",
                "card_type": "short_qa",
            },
            "validation_errors": ["empty_answer"],
            "max_attempts": 2,
        },
        "expected": {"status": "repaired"},
    }


def main():
    target = Path(
        os.environ.get(
            "LAB3_METRICS",
            OUT
            / (
                "lab3_indexed.csv"
                if os.getenv("LAB3_INDEXED") == "1"
                else "lab3_metrics.csv"
            ),
        )
    )
    completed = set()
    fields = None
    if target.exists():
        with target.open(encoding="utf8", newline="") as previous:
            rows = csv.DictReader(previous)
            fields = rows.fieldnames
            for row in rows:
                if None in row or None in row.values() or not row["scenario_ms"]:
                    raise ValueError(
                        "Incomplete CSV row; preserve the file and inspect before continuing"
                    )
                completed.add(row["case_id"])
    dataset = [case for case in cases() if case["id"] not in completed]
    if not dataset:
        print(
            "All cases recorded. Set LAB3_METRICS to a new path for an independent run."
        )
        return
    payload = "".join(
        json.dumps(
            {
                "id": r["id"],
                "input": r["input"],
                "indexed": os.getenv("LAB3_INDEXED") == "1",
            }
        )
        + "\n"
        for r in dataset
    )
    cmd = [
        "docker",
        "compose",
        "run",
        "--rm",
        "--no-deps",
        "-T",
        "agent-local",
        "python",
        "-m",
        "ml.experiment",
    ]
    with (
        subprocess.Popen(
            cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc,
        target.open("a", encoding="utf8", newline="") as f,
    ):
        proc.stdin.write(payload.encode())
        proc.stdin.close()
        writer = csv.DictWriter(f, fieldnames=fields) if fields else None
        for case in dataset:
            row = json.loads(proc.stdout.readline())
            assert row["id"] == case["id"]
            e = case["expected"]
            r = row["result"]
            cards = r.get("cards", [])
            actual = (
                r["status"]
                if "cards" not in r
                else (
                    cards[0]["card_type"]
                    if cards
                    else "failed"
                    if r.get("chunk_errors")
                    else "abstain"
                )
            )
            expected = e.get("status") or e.get("card", {}).get("card_type", "abstain")
            print(row["id"], expected, actual, row["usage"]["latency_ms"], flush=True)
            if os.environ.get("LAB3_REVIEW"):
                with Path(os.environ["LAB3_REVIEW"]).open(
                    "a", encoding="utf8"
                ) as review:
                    print(json.dumps(row, ensure_ascii=False), file=review)
            for event in row["events"]:
                values = {
                    **event,
                    "provider": "llama.cpp",
                    "scenario_ms": row["usage"]["latency_ms"],
                    "expected": expected,
                    "actual": actual,
                    "self_check": r.get("requires_self_check", ""),
                }
                if writer is None:
                    writer = csv.DictWriter(
                        f,
                        fieldnames=[*values, "chunk_id", "repair_attempt"]
                        if "chunk_id" not in values
                        else [*values, "repair_attempt"],
                    )
                    writer.writeheader()
                writer.writerow(values)
            f.flush()
        if proc.wait():
            raise RuntimeError("Experiment failed")


if __name__ == "__main__":
    main()
