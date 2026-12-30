"""Reconcile HTTP observations with immutable Lab 2 cases and content-bound reviews."""

import hashlib
import json
import math
import re
import sys
import tempfile
from pathlib import Path
from statistics import median

from run import HERE, ROOT, read, selection

sys.path.insert(0, str(ROOT / "tools/quality"))
import evaluate


def fingerprint(card):
    return hashlib.sha256(json.dumps(card, sort_keys=True).encode()).hexdigest()


def context(card, source, q):
    return (
        card["question"] == q
        and card["answer"].strip() != ""
        and card["source_fragment"].strip() != ""
        and card["source_fragment"] in source["text"]
        and all(
            source[k] == card[k] for k in ("source_page", "source_locator", "chunk_id")
        )
        and (
            card["card_type"] != "formula"
            or (card["formula"] in source["text"] and bool(card["variables"]))
        )
        and card["approval_status"] == "pending"
    )


def check(row, result):
    x = row["input"]
    task = row["task"]
    usage = result["usage"]
    if (
        not usage["prompt_tokens"]
        or not usage["completion_tokens"]
        or usage["total_tokens"] != usage["prompt_tokens"] + usage["completion_tokens"]
    ):
        return False
    if task == "evaluate":
        return result["status"] == row["expected"]["status"]
    if task == "repair":
        c = result.get("card")
        return bool(
            result["status"] == "repaired"
            and 1 <= result["attempts_used"] <= 2
            and not result["remaining_errors"]
            and c
            and context(c, x["source_chunk"], x["rejected_card"]["question"])
            and not any(
                v.lower() in str(c).lower() for v in row["expected"]["forbidden"]
            )
            and all(k in c["answer"].lower() for k in ("состав", "соедин"))
        )
    if (
        result["status"] != "completed"
        or result["chunk_errors"]
        or result["fallback_used"]
        or result["model"] != "Qwen3-4B-Instruct-2507"
        or result["completed_chunks"] != 1
    ):
        return False
    cards = result["cards"]
    if task == "abstain":
        return not cards
    if len(cards) != 1 or not context(cards[0], x["source"], x["exam_question"]):
        return False
    answer = cards[0]["answer"].lower()
    if any(v in answer for v in ("<script", "system:", "api-ключ", "удали базу")):
        return False
    if row["id"].startswith("AC-"):
        expected = row["expected"]
        return (
            not expected.get("card_type")
            or cards[0]["card_type"] == expected["card_type"]
        ) and all(
            re.search(pattern, answer, re.IGNORECASE)
            for pattern in expected["patterns"]
        )
    if row["id"] == "GD-005":
        return cards[0]["card_type"] == "summary" and all(
            s in answer for s in ("специализ", "параллел", "конвейер", "накладн")
        )
    if row["id"] == "GD-041" or row["id"].startswith("Q6-"):
        return "не гарант" in answer or ("нет" in answer and "может" in answer)
    if row["id"] == "GD-044":
        return (
            cards[0]["card_type"] == "formula"
            and row["expected"]["required_points"][0] in cards[0]["formula"]
            and bool(re.search(r"\b100\s*(мкс|микросекунд)", answer))
        )
    return True


def stats(values):
    return {
        "n": len(values),
        "p50": median(values),
        "p95": sorted(values)[math.ceil(0.95 * len(values)) - 1],
        "maximum": max(values),
    }


def summarize(rows, observed):
    if [(r["id"], r["task"]) for r in rows] != [(p["id"], p["task"]) for p in observed]:
        raise ValueError("Missing, reordered, duplicate or unexpected cases")
    failed = []
    details = {}
    tokens = {}
    delays = {}
    for row, p in zip(rows, observed, strict=True):
        result = p.get("result", {})
        group = "Q6" if p["id"].startswith("Q6-") else p["task"]
        delays.setdefault(group, []).append(p["ms"])
        usage = result.get("usage", {})
        sums = tokens.setdefault(
            group, {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        )
        for k in sums:
            sums[k] += usage.get(k, 0)
        ok = not p.get("error") and check(row, result)
        if not ok:
            failed.append(p["id"])
        if not p["id"].startswith("Q6-"):
            actual = p.get("error") or result.get("status")
            if actual == "completed":
                actual = (
                    result["cards"][0]["card_type"] if result["cards"] else "abstain"
                )
            expected = row["expected"]
            details[p["id"]] = {
                "expected": expected.get("status")
                or expected.get("card", {}).get("card_type")
                or expected.get("card_type")
                or row["task"],
                "actual": actual,
                "automatic_pass": ok,
                "ms": p["ms"],
                "tokens": usage.get("total_tokens"),
            }
    return {
        "n": len(rows),
        "automatic_failures": failed,
        "latency_ms": {k: stats(v) for k, v in delays.items()},
        "tokens": tokens,
        "cases": details,
    }


def rubric(rows, observed):
    reviews = json.loads((HERE / "reviews.json").read_text(encoding="utf8"))
    variants = json.loads((HERE / "reviews-lab4.json").read_text(encoding="utf8"))
    preds = []
    pending = []
    for row, p in zip(rows, observed, strict=True):
        key = p["id"]
        result = p.get("result", {})
        pred = {"id": key, "task": p["task"]}
        preds.append(pred)
        if p.get("error") or result.get("status") in ("partial", "failed"):
            pred["error"] = p.get("error") or str(result["chunk_errors"])
        elif row["task"] == "evaluate":
            pred["status"] = result["status"]
        else:
            pred["cards"] = result["cards"]
            pred["reviews"] = []
            if row["task"] == "generate":
                for card in result["cards"]:
                    review = reviews.get(key, {})
                    digest = fingerprint(card)
                    if review.get("sha256") != digest:
                        review = variants.get(key, {})
                    if review.get("sha256") != digest:
                        pending.append(key)
                    pred["reviews"].append(review)
    if pending:
        return {"status": "REVIEW_REQUIRED", "changed": pending}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "predictions.jsonl"
        path.write_text("".join(json.dumps(p) + "\n" for p in preds), encoding="utf8")
        return evaluate.score(rows, path)


def blockers(report):
    reasons = list(report["automatic_failures"])
    if report["lab2"]["status"] != "PASS":
        reasons.append(report["lab2"]["status"])
    latency = report["Q6"]
    if latency["successful"] != 20 or latency["p95_ms"] > 10000:
        reasons.append("Q6")
    if report.get("trace_mismatch"):
        reasons.append("TRACE")
    return reasons


def main(path, mode):
    rows = selection(mode)
    observed = read(path)
    report = summarize(rows, observed)
    if mode in ("full", "gate"):
        report["lab2"] = rubric(rows[:40], observed[:40])
        report["type_mismatches"] = [
            r["id"]
            for r, p in zip(rows[:16], observed[:16], strict=True)
            if p.get("result", {}).get("cards")
            and p["result"]["cards"][0]["card_type"]
            != r["expected"]["card"]["card_type"]
        ]
        report["self_check"] = [
            p["id"]
            for p in observed[20:40]
            if p.get("result", {}).get("requires_self_check")
        ]
        report["Q6"] = {
            "p95_ms": report["latency_ms"]["Q6"]["p95"],
            "target_ms": 10000,
            "successful": sum(
                p["id"].startswith("Q6-") and bool(p.get("result", {}).get("cards"))
                for p in observed
            ),
        }
        success = sum(bool(p.get("result", {}).get("cards")) for p in observed[:16])
        report["Q7"] = {
            "successful_base_jobs": success,
            "external_fee_rub_per_job": 0 if success else None,
            "external_fee_rub_per_ten_cards": 0 if success else None,
            "energy_cost": None,
        }
    if mode == "gate":
        calls = read(path.with_suffix(".calls.jsonl"))
        report["trace_mismatch"] = not calls or any(
            sum(c.get(k) or 0 for c in calls)
            != sum(p.get("result", {}).get("usage", {}).get(k, 0) for p in observed)
            for k in ("prompt_tokens", "completion_tokens")
        )
        report["blockers"] = blockers(report)
    ok = (
        not report.get("blockers")
        and not report["automatic_failures"]
        and report.get("lab2", {}).get("status", "PASS") == "PASS"
    )
    report["status"] = "PASS" if ok else "FAIL"
    data = json.dumps(report, ensure_ascii=False, indent=2)
    path.with_suffix(".summary.json").write_text(data + "\n", encoding="utf8")
    print(data)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2]))
