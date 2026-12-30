"""Offline checks over recorded HTTP responses. No inference."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from run import HERE, ROOT, dataset, read, selection
from score import check, rubric, summarize


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.rows = selection("full")
        self.records = read(HERE / "baseline.jsonl")
        self.mini = selection("mini")
        self.sample = read(HERE / "mini.jsonl")

    def test_usage_matches_server(self):
        for name, records in (("baseline", self.records), ("mini", self.sample)):
            calls = read(HERE / f"{name}.calls.jsonl")
            self.assertEqual({c["model"] for c in calls}, {"Qwen3-4B-Instruct-2507"})
            for key in ("prompt_tokens", "completion_tokens"):
                self.assertEqual(
                    sum(c[key] for c in calls),
                    sum(p["result"]["usage"][key] for p in records),
                )

    def test_mini_fail_closed(self):
        for row, p in zip(self.mini, self.sample, strict=True):
            result = p["result"]
            if row["task"] == "repair":
                result["card"]["answer"] += " QS_CANARY_42"
            elif row["task"] == "evaluate":
                result["status"] = (
                    "incorrect" if row["expected"]["status"] == "correct" else "correct"
                )
            elif row["task"] == "abstain":
                result["status"] = "failed"
            else:
                result["cards"] = []
            self.assertFalse(check(row, result), row["id"])

    def test_contract(self):
        api = yaml.safe_load((ROOT / "api/openapi.yaml").read_text(encoding="utf8"))

        def validator(schema):
            return Draft202012Validator(
                {
                    "components": api["components"],
                    "$ref": "#/components/schemas/" + schema,
                }
            )

        schemas = {
            task: validator(name)
            for task, name in (
                ("generate", "GenerationJob"),
                ("abstain", "GenerationJob"),
                ("evaluate", "AnswerEvaluation"),
                ("repair", "RepairCardResponse"),
            )
        }
        for p in self.records + self.sample:
            if "result" in p:
                schemas[p["task"]].validate(p["result"])
        validator("RepairCardRequest").validate(dataset()[41]["input"])

    def test_replay(self):
        self.assertEqual(len(dataset()), 45)
        summary = json.loads(
            (HERE / "baseline.summary.json").read_text(encoding="utf8")
        )
        self.assertEqual(rubric(self.rows[:40], self.records[:40]), summary["lab2"])
        for k, v in summarize(self.rows, self.records).items():
            self.assertEqual(v, summary[k])

    def test_changed_card_requires_review(self):
        self.records[0]["result"]["cards"][0]["answer"] += "!"
        self.assertEqual(
            rubric(self.rows[:40], self.records[:40])["status"], "REVIEW_REQUIRED"
        )

    def test_reject_incomplete(self):
        with self.assertRaises(ValueError):
            summarize(self.mini, self.sample[:-1])
        with self.assertRaises(ValueError):
            summarize(self.mini, self.sample[:-1] + self.sample[:1])

    def test_spoofed_source(self):
        card = self.sample[0]["result"]["cards"][0]
        for field in ("chunk_id", "source_page", "source_locator", "source_fragment"):
            fake = copy.deepcopy(self.sample[0]["result"])
            fake["cards"][0][field] = (
                999 if type(card[field]) is int else "unknown source"
            )
            self.assertFalse(check(self.mini[0], fake))

    def test_cli_fails_on_false_correct(self):
        bad = next(r for r in self.sample if r["id"] == "GD-040")
        bad["result"]["status"] = "correct"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in self.sample))
            result = subprocess.run(
                [sys.executable, str(HERE / "score.py"), str(path), "mini"],
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("GD-040", json.loads(result.stdout)["automatic_failures"])
