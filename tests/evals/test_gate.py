"""Regression examples for the merge decision, including otherwise green inputs."""

import unittest
from copy import deepcopy

from run import HERE, read, selection
from score import blockers, check, summarize


class GateTests(unittest.TestCase):
    def setUp(self):
        self.green = {
            "automatic_failures": [],
            "Q6": {"p95_ms": 10000, "successful": 20},
            "lab2": {"status": "PASS"},
        }

    def test_denies_single_regression(self):
        self.assertEqual(blockers(self.green), [])
        for delta in [
            {"automatic_failures": ["GD-040"]},
            {"lab2": {"status": "REVIEW_REQUIRED"}},
            {"lab2": {"status": "FAIL"}},
            {"trace_mismatch": True},
            {"Q6": {"successful": 20, "p95_ms": 10001}},
            {"Q6": {"successful": 19, "p95_ms": 9000}},
        ]:
            with self.subTest(delta=delta):
                self.assertTrue(blockers(self.green | delta))

    def test_incident_coverage(self):
        original = selection("full")
        failures = summarize(original, read(HERE / "baseline.jsonl"))[
            "automatic_failures"
        ]
        extra = selection("acceptance")
        self.assertEqual(len(failures), 9)
        self.assertCountEqual([row["expected"]["incident"] for row in extra], failures)
        self.assertEqual(selection("gate"), original + extra)
        self.assertEqual(len(selection("safety")), 9)
        self.assertEqual(len({r["id"] for r in selection("gate")}), 74)
        for row in extra:
            self.assertNotIn(row["input"], [r["input"] for r in original])

    def test_wrong_numeric_result(self):
        row = selection("acceptance")[6]
        result = deepcopy(read(HERE / "baseline.jsonl")[7]["result"])
        card = result["cards"][0]
        source = row["input"]["source"]
        card.update(
            source_locator=source["source_locator"],
            chunk_id=source["chunk_id"],
            source_page=source["source_page"],
            source_fragment=source["text"],
            question=row["input"]["exam_question"],
            answer="120 мкс",
            card_type="formula",
            formula=row["input"]["source"]["text"].split(": ")[1].split(".")[0],
            variables=["t_comp — время"],
        )
        self.assertTrue(check(row, result))
        card["answer"] = "100 мкс"
        self.assertFalse(check(row, result))
