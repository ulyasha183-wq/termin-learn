from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "TERMIN.LEARN-local"))

from llm_common import (  # noqa: E402
    LLMError,
    build_messages,
    covered_parts_from_missed,
    parse_evaluation,
)


class CompactLLMTests(unittest.TestCase):
    def test_prompt_requests_compact_fields(self):
        system = build_messages("Эталон", "Ответ")[0]["content"]
        self.assertIn("missed", system)
        self.assertIn("wrong", system)
        self.assertNotIn("covered_parts", system)

    def test_covered_parts_are_complement_of_missed(self):
        reference = "Основная структурная и функциональная единица живого."
        result = parse_evaluation(
            '{"score": 80, "missed": ["функциональная"], "wrong": []}',
            reference,
        )
        self.assertEqual(result["score"], 80)
        self.assertEqual(result["missed_parts"], ["функциональная"])
        self.assertNotIn("функциональная", " ".join(result["covered_parts"]).lower())
        self.assertEqual(
            result["covered_parts"],
            covered_parts_from_missed(reference, ["функциональная"]),
        )

    def test_fenced_json_and_wrong_parts(self):
        result = parse_evaluation(
            '```json\n{"score": 55, "missed": [], "wrong": ["лишнее"]}\n```',
            "Короткий эталон.",
        )
        self.assertEqual(result["score"], 55)
        self.assertEqual(result["wrong_parts"], ["лишнее"])
        self.assertEqual(result["covered_parts"], ["Короткий эталон."])

    def test_invalid_json_and_missing_fields(self):
        with self.assertRaises(LLMError):
            parse_evaluation("не json", "Эталон.")
        with self.assertRaises(LLMError):
            parse_evaluation('{"score": 50, "wrong": []}', "Эталон.")


if __name__ == "__main__":
    unittest.main()
