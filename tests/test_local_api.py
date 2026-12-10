from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[1]
TMP_DIR = Path(__file__).resolve().parent / "_tmp"
TMP_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = TMP_DIR / "local_api.db"
for candidate in (DB_PATH, Path(str(DB_PATH) + "-wal"), Path(str(DB_PATH) + "-shm")):
    if candidate.exists():
        candidate.unlink()
os.environ["TERMIN_DB"] = str(DB_PATH)
sys.path.insert(0, str(ROOT / "TERMIN.LEARN-local"))

import app as app_module  # noqa: E402
import llm  # noqa: E402

CALLS: list[dict] = []


def fake_status(_api_key="", selected_model=None):
    model = llm.normalize_model(selected_model)
    return {
        "kind": "local",
        "label": "Локальная LLM (Ollama)",
        "model": model,
        "default_model": llm.DEFAULT_MODEL,
        "model_options": llm.get_model_options(),
        "endpoint": "http://localhost:11434/v1/",
        "installed": True,
        "running": True,
        "model_present": True,
        "models": ["qwen2.5:3b", "qwen2.5:7b"],
        "installed_models": ["qwen2.5:3b", "qwen2.5:7b"],
        "ready": True,
        "message": "ok",
    }


def fake_evaluate(definition, answer, api_key="", model=None):
    CALLS.append({"model": model, "answer": answer})
    return {
        "covered_parts": [definition],
        "missed_parts": [],
        "wrong_parts": [],
        "score": 88,
    }


llm.get_status = fake_status
llm.evaluate_answer = fake_evaluate
app_module.app.testing = True


class LocalApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app_module.app.test_client()

    def setUp(self):
        CALLS.clear()

    @staticmethod
    def body(response):
        return json.loads(response.get_data(as_text=True))

    def upload_one_term(self):
        document = Document()
        document.add_paragraph("Клетка — основная единица живого.")
        buffer = io.BytesIO()
        document.save(buffer)
        buffer.seek(0)
        response = self.client.post(
            "/api/topics",
            data={"name": "Тест", "file": (buffer, "test.docx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return self.body(response)["topic"]["id"]

    def start(self, topic_id, check_mode):
        response = self.client.post(
            f"/api/topics/{topic_id}/sessions",
            json={"mode": "ordered", "check_mode": check_mode},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        payload = self.body(response)
        return payload["session"], payload["question"]

    def answer(self, session_id, item_id, text):
        return self.client.post(
            f"/api/sessions/{session_id}/answer",
            json={"item_id": item_id, "answer": text},
        )

    def test_model_setting_and_answer_cache(self):
        settings = self.body(self.client.get("/api/settings"))
        self.assertEqual(settings["llm"]["model"], "qwen2.5:3b")
        self.assertEqual(len(settings["llm"]["model_options"]), 2)

        response = self.client.post(
            "/api/settings",
            json={"threshold": 70, "local_model": "qwen2.5:7b"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.body(response)["llm"]["model"], "qwen2.5:7b")
        self.assertEqual(
            self.client.post(
                "/api/settings",
                json={"threshold": 70, "local_model": "invalid"},
            ).status_code,
            400,
        )
        self.client.post(
            "/api/settings",
            json={"threshold": 70, "local_model": "qwen2.5:3b"},
        )

        topic_id = self.upload_one_term()

        session, question = self.start(topic_id, "per_term")
        response = self.answer(session["id"], question["item_id"], "Ответ 1")
        data = self.body(response)
        self.assertEqual(response.status_code, 200, data)
        self.assertFalse(data["cached"])
        self.assertEqual(len(CALLS), 1)
        self.assertEqual(CALLS[0]["model"], "qwen2.5:3b")
        self.client.post(f"/api/sessions/{session['id']}/finish")

        session, question = self.start(topic_id, "per_term")
        response = self.answer(session["id"], question["item_id"], "  ОТВЕТ   1 ")
        data = self.body(response)
        self.assertTrue(data["cached"])
        self.assertEqual(len(CALLS), 1)
        self.client.post(f"/api/sessions/{session['id']}/finish")

        session, question = self.start(topic_id, "batch")
        response = self.answer(session["id"], question["item_id"], "другой ответ")
        data = self.body(response)
        self.assertFalse(data["cached"])
        self.assertEqual(len(CALLS), 2)
        response = self.client.post(f"/api/sessions/{session['id']}/finish")
        self.assertFalse(self.body(response)["summary"]["details"][0]["cached"])

        session, question = self.start(topic_id, "batch")
        response = self.answer(session["id"], question["item_id"], "ответ 1")
        data = self.body(response)
        self.assertTrue(data["cached"])
        self.assertEqual(len(CALLS), 2)
        response = self.client.post(f"/api/sessions/{session['id']}/finish")
        self.assertTrue(self.body(response)["summary"]["details"][0]["cached"])

        self.client.post(
            "/api/settings",
            json={"threshold": 70, "local_model": "qwen2.5:7b"},
        )
        session, question = self.start(topic_id, "per_term")
        response = self.answer(session["id"], question["item_id"], "ответ 1")
        data = self.body(response)
        self.assertFalse(data["cached"])
        self.assertEqual(len(CALLS), 3)
        self.assertEqual(CALLS[-1]["model"], "qwen2.5:7b")
        self.client.post(f"/api/sessions/{session['id']}/finish")

        with closing(sqlite3.connect(DB_PATH)) as conn:
            rows = conn.execute(
                "SELECT model, answer_norm, hit_count FROM answer_cache ORDER BY id"
            ).fetchall()
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0][:2], ("qwen2.5:3b", "ответ 1"))
            self.assertEqual(rows[0][2], 2)

    @classmethod
    def tearDownClass(cls):
        for candidate in (DB_PATH, Path(str(DB_PATH) + "-wal"), Path(str(DB_PATH) + "-shm")):
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    unittest.main()
