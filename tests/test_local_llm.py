from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "TERMIN.LEARN-local"))

import llm  # noqa: E402


class LocalModelTests(unittest.TestCase):
    def test_default_model(self):
        self.assertEqual(llm.DEFAULT_MODEL, "qwen2.5:3b")
        self.assertEqual(llm.normalize_model(None), "qwen2.5:3b")
        self.assertEqual(llm.normalize_model("unknown"), "qwen2.5:3b")

    def test_model_options(self):
        options = llm.get_model_options()
        self.assertEqual([item["id"] for item in options], ["qwen2.5:3b", "qwen2.5:7b"])
        self.assertTrue(all("description" in item for item in options))

    def test_settings_update_validation(self):
        self.assertEqual(
            llm.settings_updates({"local_model": "qwen2.5:7b"}),
            {"local_model": "qwen2.5:7b"},
        )
        with self.assertRaises(ValueError):
            llm.settings_updates({"local_model": "bad-model"})


if __name__ == "__main__":
    unittest.main()
