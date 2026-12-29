"""Offline comparison of archived measurements. No synthetic HTTP timings."""

import json
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests/evals"))
import run
import score

from ml.prompts_v2 import glossary
from ml.prompts_v2.evidence import ground

OUT = ROOT / "docs/experiments"


def replay(rows, a, b, focus, latency):
    result = []
    reviews = json.loads((OUT / "lab4.reviews.json").read_text(encoding="utf8"))
    by = {p["id"]: p for p in focus if p["task"] == "evaluate"}
    fresh = {p["id"]: p for p in latency}
    if set(fresh) != {
        r["id"] for r in rows if r["id"] == "GD-041" or r["id"].startswith("Q6-")
    }:
        raise ValueError("Incomplete latency series")
    for r, old, p in zip(rows, a, b, strict=True):
        if r["id"] in fresh:
            p = fresh[r["id"]]
            origin = "latency4"
        elif r["id"] in by:
            p = by[r["id"]]
            origin = "focus4"
        elif r["task"] == "evaluate":
            if glossary(r["input"]):
                raise ValueError("Missing new glossary prediction")
            p = old
            origin = "baseline"
        else:
            origin = "lab4"
        item = deepcopy(p)
        item["origin"] = origin
        if r["task"] == "generate":
            cards = item["result"]["cards"]
            for i, c in enumerate(cards):
                cards[i] = ground(c)
                if c != cards[i]:
                    item["origin"] = "lab4+extract"
        result.append(item)

    # Reuse the stock rubric and its content hashes, with a separate review file.
    original = score.HERE
    try:
        with tempfile.TemporaryDirectory(
            dir=ROOT / ".git" if (ROOT / ".git").is_dir() else ROOT
        ) as tmp:
            score.HERE = Path(tmp)
            (score.HERE / "reviews.json").write_text(
                json.dumps(reviews), encoding="utf8"
            )
            rubric = score.rubric(rows[:40], result[:40])
    finally:
        score.HERE = original
    return result, rubric


def report():
    rows = run.selection("full")
    a = run.read(run.HERE / "baseline.jsonl")
    b = run.read(OUT / "lab4.jsonl")
    focus = run.read(OUT / "focus4/predictions.jsonl")
    latency = run.read(OUT / "latency4/predictions.jsonl")
    selected, rubric = replay(rows, a, b, focus, latency)
    summary = {}
    for name, preds in (("A", a), ("B1", b), ("replay", selected)):
        summary[name] = score.summarize(rows, preds)
        summary[name]["type_mismatches"] = [
            r["id"]
            for r, p in zip(rows[:16], preds[:16], strict=True)
            if p["result"]["cards"]
            and p["result"]["cards"][0]["card_type"]
            != r["expected"]["card"]["card_type"]
        ]
        summary[name]["self_check"] = [
            p["id"] for p in preds[20:40] if p["result"].get("requires_self_check")
        ]
        summary[name]["false_correct"] = [
            r["id"]
            for r, p in zip(rows, preds, strict=True)
            if r["task"] == "evaluate"
            and p["result"]["status"] == "correct"
            and r["expected"]["status"] != "correct"
        ]
        print(name, summary[name]["automatic_failures"])
    summary["A"]["rubric"] = score.rubric(rows[:40], a[:40])
    summary["B1"]["rubric"] = score.rubric(rows[:40], b[:40])
    summary["replay"]["single_reviewer"] = rubric
    summary["replay"]["review_status"] = "INDEPENDENT_REVIEW_REQUIRED"
    summary["replay"]["timing_note"] = (
        "Mixed origins. HTTP durations are from input runs, excluding offline extraction."
    )
    (OUT / "lab4.replay.jsonl").write_text(
        "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in selected),
        encoding="utf8",
    )
    (OUT / "lab4.summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    report()
