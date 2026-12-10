"""TERMIN.LEARN — Flask-бэкенд локальной версии.

Содержит выбор локальной модели Ollama, кэш повторных ответов, базу данных,
парсинг DOCX/XLSX/CSV и API тем и сеансов.
"""

from __future__ import annotations

import json
import os
import random
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request

import llm
from config import APP_VARIANT, APP_VARIANT_LABEL, APP_VERSION
from parsers import ParseError, SUPPORTED_EXTENSIONS, parse_upload

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("TERMIN_DB", DATA_DIR / "termin_learn.db"))
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_TERMS = 5000
MAX_ANSWER_LENGTH = 5000
DEFAULT_THRESHOLD = 70

SCHEMA = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_filename TEXT,
    created_at TEXT NOT NULL,
    last_score REAL,
    last_session_at TEXT
);

CREATE TABLE IF NOT EXISTS terms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    term TEXT NOT NULL,
    definition TEXT NOT NULL,
    position INTEGER NOT NULL,
    last_score REAL,
    last_answered_at TEXT,
    last_skipped INTEGER NOT NULL DEFAULT 0,
    last_skipped_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK (mode IN ('ordered', 'shuffled', 'difficult')),
    check_mode TEXT NOT NULL DEFAULT 'per_term' CHECK (check_mode IN ('per_term', 'batch')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'finished')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    threshold REAL NOT NULL,
    initial_count INTEGER NOT NULL DEFAULT 0,
    total_answered INTEGER NOT NULL DEFAULT 0,
    average_score REAL
);

CREATE TABLE IF NOT EXISTS session_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'answered')),
    answer TEXT,
    result_json TEXT,
    score REAL,
    answered_at TEXT,
    is_skipped INTEGER NOT NULL DEFAULT 0,
    skip_count INTEGER NOT NULL DEFAULT 0,
    skipped_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS answer_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    answer_norm TEXT NOT NULL,
    answer_text TEXT NOT NULL,
    covered_json TEXT NOT NULL,
    missed_json TEXT NOT NULL,
    wrong_json TEXT NOT NULL,
    score REAL NOT NULL,
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE(term_id, model, answer_norm)
);

CREATE INDEX IF NOT EXISTS idx_terms_topic ON terms(topic_id, position);
CREATE INDEX IF NOT EXISTS idx_terms_score ON terms(topic_id, last_score);
CREATE INDEX IF NOT EXISTS idx_sessions_topic ON sessions(topic_id);
CREATE INDEX IF NOT EXISTS idx_items_session ON session_items(session_id, status, position);
CREATE INDEX IF NOT EXISTS idx_answer_cache_topic ON answer_cache(topic_id, term_id);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_answer(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).casefold()


def _add_column_if_missing(
    conn: sqlite3.Connection, table: str, column: str, definition: str
) -> None:
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def migrate_db(conn: sqlite3.Connection) -> None:
    """Дополняет базу новыми полями, не ломая уже сохранённые темы."""
    _add_column_if_missing(conn, "terms", "last_skipped", "INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "terms", "last_skipped_at", "TEXT")
    _add_column_if_missing(
        conn, "sessions", "check_mode", "TEXT NOT NULL DEFAULT 'per_term'"
    )
    _add_column_if_missing(
        conn, "session_items", "is_skipped", "INTEGER NOT NULL DEFAULT 0"
    )
    _add_column_if_missing(
        conn, "session_items", "skip_count", "INTEGER NOT NULL DEFAULT 0"
    )
    _add_column_if_missing(conn, "session_items", "skipped_at", "TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_terms_skipped ON terms(topic_id, last_skipped)"
    )


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.executescript(SCHEMA)
        migrate_db(conn)
        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES('threshold', ?)",
            (str(DEFAULT_THRESHOLD),),
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES('local_model', ?)",
            (llm.DEFAULT_MODEL,),
        )
        conn.commit()


app = Flask(
    __name__,
    static_folder=str(BASE_DIR / "static"),
    template_folder=str(BASE_DIR / "templates"),
)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["JSON_AS_ASCII"] = False
app.json.ensure_ascii = False

init_db()


@app.context_processor
def inject_app_version():
    """Передаёт версию в шаблон для сброса кэша CSS/JS после обновлений."""
    return {"app_version": APP_VERSION}


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH, timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exception=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def error_response(message: str, status: int = 400):
    return jsonify({"error": message}), status


def read_settings() -> dict:
    db = get_db()
    rows = db.execute("SELECT key, value FROM settings").fetchall()
    raw = {row["key"]: row["value"] for row in rows}
    try:
        threshold = int(float(raw.get("threshold", DEFAULT_THRESHOLD)))
    except (TypeError, ValueError):
        threshold = DEFAULT_THRESHOLD
    threshold = min(100, max(1, threshold))
    return {
        "threshold": threshold,
        "deepseek_api_key": (raw.get("deepseek_api_key") or "").strip(),
        "local_model": llm.normalize_model(raw.get("local_model")),
    }


def build_settings_response() -> dict:
    settings = read_settings()
    status = llm.get_status(
        settings.get("deepseek_api_key", ""),
        settings["local_model"],
    )
    return {
        "variant": APP_VARIANT,
        "variant_label": APP_VARIANT_LABEL,
        "app_version": APP_VERSION,
        "threshold": settings["threshold"],
        "llm": status,
    }


def topic_to_dict(row: sqlite3.Row) -> dict:
    last_score = row["last_score"]
    return {
        "id": row["id"],
        "name": row["name"],
        "source_filename": row["source_filename"],
        "created_at": row["created_at"],
        "term_count": row["term_count"],
        "difficult_count": row["difficult_count"],
        "last_score": round(float(last_score), 1) if last_score is not None else None,
        "last_session_at": row["last_session_at"],
        "has_progress": row["last_session_at"] is not None,
    }


def get_topic(topic_id: int):
    return get_db().execute("SELECT * FROM topics WHERE id = ?", (topic_id,)).fetchone()


def get_session(session_id: int):
    return get_db().execute(
        "SELECT * FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()


def count_session_items(session_id: int, status: str | None = None) -> int:
    db = get_db()
    if status is None:
        row = db.execute(
            "SELECT COUNT(*) AS n FROM session_items WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    elif status == "answered":
        row = db.execute(
            "SELECT COUNT(*) AS n FROM session_items "
            "WHERE session_id = ? AND status = 'answered' AND is_skipped = 0",
            (session_id,),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT COUNT(*) AS n FROM session_items WHERE session_id = ? AND status = ?",
            (session_id, status),
        ).fetchone()
    return int(row["n"])


def count_skipped(session_id: int) -> int:
    row = get_db().execute(
        "SELECT COUNT(*) AS n FROM session_items "
        "WHERE session_id = ? AND is_skipped = 1",
        (session_id,),
    ).fetchone()
    return int(row["n"])


def current_question(session_id: int):
    db = get_db()
    row = db.execute(
        """
        SELECT si.id AS item_id, si.position, si.skip_count, t.id AS term_id, t.term
        FROM session_items si
        JOIN terms t ON t.id = si.term_id
        WHERE si.session_id = ? AND si.status = 'pending'
        ORDER BY si.position, si.id
        LIMIT 1
        """,
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    answered = count_session_items(session_id, "answered")
    remaining = count_session_items(session_id, "pending")
    total = count_session_items(session_id)
    return {
        "item_id": row["item_id"],
        "term_id": row["term_id"],
        "term": row["term"],
        "position": row["position"],
        "skip_count": int(row["skip_count"] or 0),
        "answered_count": answered,
        "remaining_count": remaining,
        "total_items": total,
    }


def summary_for_session(session: sqlite3.Row) -> dict:
    db = get_db()
    topic = get_topic(session["topic_id"])
    answered = count_session_items(session["id"], "answered")
    skipped = count_skipped(session["id"])
    check_mode = session["check_mode"] or "per_term"
    if session["status"] == "finished":
        score = session["average_score"]
        finished_at = session["finished_at"]
    else:
        rows = db.execute(
            "SELECT score FROM session_items "
            "WHERE session_id = ? AND status = 'answered' AND is_skipped = 0",
            (session["id"],),
        ).fetchall()
        scores = [float(r["score"]) for r in rows if r["score"] is not None]
        score = round(sum(scores) / len(scores), 1) if scores else None
        finished_at = None

    result = {
        "session_id": session["id"],
        "topic_id": session["topic_id"],
        "topic_name": topic["name"] if topic else "Тема удалена",
        "mode": session["mode"],
        "check_mode": check_mode,
        "score": round(float(score), 1) if score is not None else None,
        "answered_count": answered,
        "skipped_count": skipped,
        "initial_count": session["initial_count"],
        "threshold": session["threshold"],
        "finished_at": finished_at,
        "status": session["status"],
    }

    if check_mode == "batch":
        rows = db.execute(
            """
            SELECT si.term_id, si.answer, si.result_json, si.score, si.position,
                   t.term, t.definition
            FROM session_items si
            JOIN terms t ON t.id = si.term_id
            WHERE si.session_id = ? AND si.status = 'answered' AND si.is_skipped = 0
            ORDER BY si.position, si.id
            """,
            (session["id"],),
        ).fetchall()
        attempts: dict[int, int] = {}
        details = []
        for row in rows:
            attempts[row["term_id"]] = attempts.get(row["term_id"], 0) + 1
            try:
                evaluation = json.loads(row["result_json"]) if row["result_json"] else {}
            except (TypeError, ValueError):
                evaluation = {}
            details.append(
                {
                    "term_id": row["term_id"],
                    "term": row["term"],
                    "reference": row["definition"],
                    "answer": row["answer"] or "",
                    "covered_parts": evaluation.get("covered_parts", []),
                    "missed_parts": evaluation.get("missed_parts", []),
                    "wrong_parts": evaluation.get("wrong_parts", []),
                    "score": round(float(row["score"]), 1)
                    if row["score"] is not None
                    else None,
                    "attempt": attempts[row["term_id"]],
                    "cached": bool(evaluation.get("cached", False)),
                    "model": evaluation.get("model"),
                }
            )
        result["details"] = details

    return result


def request_json() -> dict:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


@app.after_request
def add_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.path.startswith("/api/") or request.path == "/":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(413)
def too_large(_error):
    return error_response("Файл слишком большой. Максимальный размер — 25 МБ.", 413)


@app.errorhandler(404)
def not_found(_error):
    if request.path.startswith("/api/"):
        return error_response("Запрос не найден.", 404)
    return render_template("index.html"), 404


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/health")
def health():
    return jsonify({"status": "ok", "variant": APP_VARIANT, "version": APP_VERSION})


@app.get("/api/settings")
def get_settings():
    return jsonify(build_settings_response())


@app.post("/api/settings")
def update_settings():
    payload = request_json()
    current = read_settings()

    threshold_raw = payload.get("threshold", current["threshold"])
    try:
        threshold = int(threshold_raw)
    except (TypeError, ValueError):
        return error_response("Порог должен быть целым числом от 1 до 100.")
    if threshold < 1 or threshold > 100:
        return error_response("Порог должен быть целым числом от 1 до 100.")

    try:
        updates = llm.settings_updates(payload)
    except ValueError as exc:
        return error_response(str(exc))

    db = get_db()
    try:
        db.execute(
            "INSERT INTO settings(key, value) VALUES('threshold', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(threshold),),
        )
        for key, value in updates.items():
            db.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return error_response("Не удалось сохранить настройки.", 500)

    return jsonify(build_settings_response())


@app.get("/api/llm/status")
def llm_status():
    settings = read_settings()
    requested = request.args.get("model")
    selected_model = llm.normalize_model(requested or settings["local_model"])
    return jsonify(
        llm.get_status(settings.get("deepseek_api_key", ""), selected_model)
    )


@app.get("/api/topics")
def list_topics():
    settings = read_settings()
    db = get_db()
    rows = db.execute(
        """
        SELECT t.*,
               (SELECT COUNT(*) FROM terms WHERE topic_id = t.id) AS term_count,
               (SELECT COUNT(*) FROM terms
                 WHERE topic_id = t.id
                   AND ((last_score IS NOT NULL AND last_score < ?)
                        OR last_skipped = 1)) AS difficult_count
        FROM topics t
        ORDER BY COALESCE(t.last_session_at, t.created_at) DESC, t.id DESC
        """,
        (settings["threshold"],),
    ).fetchall()
    return jsonify({"topics": [topic_to_dict(r) for r in rows]})


@app.post("/api/topics")
def upload_topic():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return error_response("Выберите файл .docx, .xlsx или .csv.")

    filename = os.path.basename(uploaded.filename)
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        return error_response(
            "Поддерживаются файлы .docx, .xlsx и .csv. "
            "Загрузите документ Word, таблицу Excel или CSV."
        )

    raw = uploaded.read()
    if not raw:
        return error_response("Файл пустой.")
    if len(raw) > MAX_UPLOAD_BYTES:
        return error_response("Файл слишком большой. Максимальный размер — 25 МБ.", 413)

    try:
        terms = parse_upload(filename, raw)
    except ParseError as exc:
        return error_response(str(exc))

    if not terms:
        return error_response(
            "В файле не найдено ни одного термина. "
            "Для .docx нужен формат «Термин — определение» на каждой строке. "
            "Для .xlsx и .csv первый столбец — термин, второй — определение."
        )
    if len(terms) > MAX_TERMS:
        return error_response(
            f"В файле больше {MAX_TERMS} терминов. Разделите тему на несколько файлов."
        )

    name = (request.form.get("name") or "").strip()
    if not name:
        name = Path(filename).stem.strip()
    if len(name) > 120:
        return error_response("Название темы не должно превышать 120 символов.")

    db = get_db()
    created_at = utcnow()
    try:
        cursor = db.execute(
            "INSERT INTO topics(name, source_filename, created_at) VALUES(?, ?, ?)",
            (name, filename, created_at),
        )
        topic_id = int(cursor.lastrowid)
        db.executemany(
            "INSERT INTO terms(topic_id, term, definition, position) VALUES(?, ?, ?, ?)",
            [
                (topic_id, term, definition, index)
                for index, (term, definition) in enumerate(terms, start=1)
            ],
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return error_response("Не удалось сохранить тему в базе данных.", 500)

    row = db.execute(
        """
        SELECT t.*,
               (SELECT COUNT(*) FROM terms WHERE topic_id = t.id) AS term_count,
               0 AS difficult_count
        FROM topics t WHERE t.id = ?
        """,
        (topic_id,),
    ).fetchone()
    return jsonify({"topic": topic_to_dict(row)}), 201


@app.delete("/api/topics/<int:topic_id>")
def delete_topic(topic_id: int):
    db = get_db()
    row = get_topic(topic_id)
    if row is None:
        return error_response("Тема не найдена.", 404)
    try:
        db.execute("DELETE FROM topics WHERE id = ?", (topic_id,))
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return error_response("Не удалось удалить тему.", 500)
    return jsonify({"ok": True})


@app.get("/api/topics/<int:topic_id>/terms")
def topic_terms(topic_id: int):
    topic = get_topic(topic_id)
    if topic is None:
        return error_response("Тема не найдена.", 404)
    rows = get_db().execute(
        """
        SELECT id, term, definition, position, last_score, last_skipped, last_skipped_at
        FROM terms WHERE topic_id = ? ORDER BY position, id
        """,
        (topic_id,),
    ).fetchall()
    return jsonify(
        {
            "topic": {"id": topic["id"], "name": topic["name"]},
            "terms": [
                {
                    "id": row["id"],
                    "term": row["term"],
                    "definition": row["definition"],
                    "last_score": round(float(row["last_score"]), 1)
                    if row["last_score"] is not None
                    else None,
                    "last_skipped": bool(row["last_skipped"]),
                    "last_skipped_at": row["last_skipped_at"],
                }
                for row in rows
            ],
        }
    )


@app.post("/api/topics/<int:topic_id>/sessions")
def create_session(topic_id: int):
    payload = request_json()
    mode = str(payload.get("mode", "")).strip()
    if mode not in {"ordered", "shuffled", "difficult"}:
        return error_response("Неизвестный режим прохождения.")
    check_mode = str(payload.get("check_mode", "per_term")).strip()
    if check_mode not in {"per_term", "batch"}:
        return error_response("Неизвестный способ проверки.")

    topic = get_topic(topic_id)
    if topic is None:
        return error_response("Тема не найдена.", 404)

    settings = read_settings()
    threshold = settings["threshold"]
    db = get_db()

    if mode == "difficult":
        if topic["last_session_at"] is None:
            return error_response(
                "Режим «Трудные» станет доступен после первого прохождения темы.", 409
            )
        rows = db.execute(
            """
            SELECT id, term FROM terms
            WHERE topic_id = ?
              AND ((last_score IS NOT NULL AND last_score < ?) OR last_skipped = 1)
            ORDER BY id
            """,
            (topic_id, threshold),
        ).fetchall()
        if not rows:
            return error_response(
                f"Трудных терминов нет: все изученные термины дали точность "
                f"не ниже {threshold}%, и пропущенных терминов тоже нет. "
                "Измените порог в настройках или пройдите тему заново.",
                409,
            )
        terms = [dict(row) for row in rows]
        random.shuffle(terms)
    else:
        rows = db.execute(
            "SELECT id, term FROM terms WHERE topic_id = ? ORDER BY position, id",
            (topic_id,),
        ).fetchall()
        terms = [dict(row) for row in rows]
        if not terms:
            return error_response("В теме нет терминов.", 409)
        if mode == "shuffled":
            random.shuffle(terms)

    started_at = utcnow()
    try:
        cursor = db.execute(
            """
            INSERT INTO sessions(topic_id, mode, check_mode, status, started_at, threshold, initial_count)
            VALUES(?, ?, ?, 'active', ?, ?, ?)
            """,
            (topic_id, mode, check_mode, started_at, threshold, len(terms)),
        )
        session_id = int(cursor.lastrowid)
        db.executemany(
            """
            INSERT INTO session_items(session_id, term_id, position, status)
            VALUES(?, ?, ?, 'pending')
            """,
            [(session_id, item["id"], index) for index, item in enumerate(terms, start=1)],
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return error_response("Не удалось начать сеанс.", 500)

    question = current_question(session_id)
    return (
        jsonify(
            {
                "session": {
                    "id": session_id,
                    "topic_id": topic_id,
                    "topic_name": topic["name"],
                    "mode": mode,
                    "check_mode": check_mode,
                    "threshold": threshold,
                    "initial_count": len(terms),
                    "answered_count": 0,
                },
                "question": question,
            }
        ),
        201,
    )


@app.get("/api/sessions/<int:session_id>/next")
def next_question(session_id: int):
    session = get_session(session_id)
    if session is None:
        return error_response("Сеанс не найден.", 404)
    if session["status"] != "active":
        return jsonify({"done": True, "finished": True})
    question = current_question(session_id)
    if question is None:
        return jsonify({"done": True, "finished": False})
    return jsonify({"done": False, "question": question})


@app.post("/api/sessions/<int:session_id>/answer")
def answer_question(session_id: int):
    payload = request_json()
    try:
        item_id = int(payload.get("item_id"))
    except (TypeError, ValueError):
        return error_response("Некорректная карточка.")

    answer = payload.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        return error_response("Введите ответ.")
    answer = answer.strip()
    if len(answer) > MAX_ANSWER_LENGTH:
        return error_response(
            f"Ответ слишком длинный. Максимум — {MAX_ANSWER_LENGTH} символов."
        )

    session = get_session(session_id)
    if session is None:
        return error_response("Сеанс не найден.", 404)
    if session["status"] != "active":
        return error_response("Сеанс уже завершён.", 409)

    db = get_db()
    item = db.execute(
        """
        SELECT si.*, t.term, t.definition
        FROM session_items si
        JOIN terms t ON t.id = si.term_id
        WHERE si.id = ? AND si.session_id = ?
        """,
        (item_id, session_id),
    ).fetchone()
    if item is None:
        return error_response("Карточка не найдена.", 404)
    if item["status"] != "pending":
        return error_response("Этот термин уже отвечен.", 409)

    first_pending = db.execute(
        """
        SELECT id FROM session_items
        WHERE session_id = ? AND status = 'pending'
        ORDER BY position, id LIMIT 1
        """,
        (session_id,),
    ).fetchone()
    if first_pending is None or int(first_pending["id"]) != item_id:
        return error_response("Эта карточка уже неактивна. Откройте следующий термин.", 409)

    settings = read_settings()
    selected_model = settings["local_model"]
    answer_norm = normalize_answer(answer)

    cached = False
    evaluation = None
    cache_row = db.execute(
        """
        SELECT id, score, covered_json, missed_json, wrong_json
        FROM answer_cache
        WHERE term_id = ? AND model = ? AND answer_norm = ?
        LIMIT 1
        """,
        (item["term_id"], selected_model, answer_norm),
    ).fetchone()
    if cache_row is not None:
        try:
            covered = json.loads(cache_row["covered_json"])
            missed = json.loads(cache_row["missed_json"])
            wrong = json.loads(cache_row["wrong_json"])
            if not all(isinstance(part, list) for part in (covered, missed, wrong)):
                raise ValueError("invalid cached lists")
            evaluation = {
                "covered_parts": covered,
                "missed_parts": missed,
                "wrong_parts": wrong,
                "score": float(cache_row["score"]),
            }
            cached = True
        except (TypeError, ValueError, json.JSONDecodeError):
            evaluation = None

    if evaluation is None:
        try:
            evaluation = llm.evaluate_answer(
                item["definition"],
                answer,
                settings.get("deepseek_api_key", ""),
                model=selected_model,
            )
        except llm.LLMError as exc:
            return error_response(str(exc), getattr(exc, "http_status", 502))
        except Exception:
            app.logger.exception("Unexpected LLM error")
            return error_response(
                "Не удалось получить оценку от языковой модели. Попробуйте ещё раз.", 502
            )

    score = float(evaluation["score"])
    now = utcnow()
    cached_result = {
        **evaluation,
        "cached": cached,
        "model": selected_model,
    }
    requeued = False
    try:
        with db:
            updated = db.execute(
                """
                UPDATE session_items
                SET status = 'answered', answer = ?, result_json = ?, score = ?, answered_at = ?,
                    is_skipped = 0, skipped_at = NULL
                WHERE id = ? AND status = 'pending'
                """,
                (
                    answer,
                    llm.dumps_result(cached_result),
                    score,
                    now,
                    item_id,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeError("item_already_answered")

            db.execute(
                "UPDATE terms SET last_score = ?, last_answered_at = ?, "
                "last_skipped = 0, last_skipped_at = NULL WHERE id = ?",
                (score, now, item["term_id"]),
            )

            if cached and cache_row is not None:
                db.execute(
                    "UPDATE answer_cache "
                    "SET last_used_at = ?, hit_count = hit_count + 1 WHERE id = ?",
                    (now, cache_row["id"]),
                )
            else:
                db.execute(
                    """
                    INSERT INTO answer_cache(
                        topic_id, term_id, model, answer_norm, answer_text,
                        covered_json, missed_json, wrong_json, score,
                        created_at, last_used_at, hit_count
                    )
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                    ON CONFLICT(term_id, model, answer_norm) DO UPDATE SET
                        answer_text = excluded.answer_text,
                        covered_json = excluded.covered_json,
                        missed_json = excluded.missed_json,
                        wrong_json = excluded.wrong_json,
                        score = excluded.score,
                        last_used_at = excluded.last_used_at
                    """,
                    (
                        session["topic_id"],
                        item["term_id"],
                        selected_model,
                        answer_norm,
                        answer,
                        json.dumps(evaluation["covered_parts"], ensure_ascii=False),
                        json.dumps(evaluation["missed_parts"], ensure_ascii=False),
                        json.dumps(evaluation["wrong_parts"], ensure_ascii=False),
                        score,
                        now,
                        now,
                    ),
                )

            if session["mode"] == "difficult" and score < float(session["threshold"]):
                max_position = db.execute(
                    "SELECT COALESCE(MAX(position), 0) AS n FROM session_items WHERE session_id = ?",
                    (session_id,),
                ).fetchone()["n"]
                db.execute(
                    """
                    INSERT INTO session_items(session_id, term_id, position, status)
                    VALUES(?, ?, ?, 'pending')
                    """,
                    (session_id, item["term_id"], int(max_position) + 1),
                )
                requeued = True
    except RuntimeError:
        db.rollback()
        return error_response("Этот термин уже отвечен. Обновите карточку.", 409)
    except sqlite3.Error:
        db.rollback()
        app.logger.exception("Database error while saving answer")
        return error_response("Не удалось сохранить ответ.", 500)

    answered_count = count_session_items(session_id, "answered")
    pending_count = count_session_items(session_id, "pending")
    next_item = None
    if session["check_mode"] == "batch" and pending_count:
        next_item = current_question(session_id)
    return jsonify(
        {
            "result": {
                "term": item["term"],
                "reference": item["definition"],
                "answer": answer,
                "covered_parts": evaluation["covered_parts"],
                "missed_parts": evaluation["missed_parts"],
                "wrong_parts": evaluation["wrong_parts"],
                "score": evaluation["score"],
            },
            "cached": cached,
            "model": selected_model,
            "requeued": requeued,
            "is_last": pending_count == 0,
            "answered_count": answered_count,
            "skipped_count": count_skipped(session_id),
            "pending_count": pending_count,
            "next_question": next_item,
        }
    )


@app.post("/api/sessions/<int:session_id>/skip")
def skip_question(session_id: int):
    payload = request_json()
    try:
        item_id = int(payload.get("item_id"))
    except (TypeError, ValueError):
        return error_response("Некорректная карточка.")

    session = get_session(session_id)
    if session is None:
        return error_response("Сеанс не найден.", 404)
    if session["status"] != "active":
        return error_response("Сеанс уже завершён.", 409)

    db = get_db()
    item = db.execute(
        """
        SELECT si.*, t.term
        FROM session_items si
        JOIN terms t ON t.id = si.term_id
        WHERE si.id = ? AND si.session_id = ?
        """,
        (item_id, session_id),
    ).fetchone()
    if item is None:
        return error_response("Карточка не найдена.", 404)
    if item["status"] != "pending":
        return error_response("Этот термин уже неактивен.", 409)

    first_pending = db.execute(
        """
        SELECT id FROM session_items
        WHERE session_id = ? AND status = 'pending'
        ORDER BY position, id LIMIT 1
        """,
        (session_id,),
    ).fetchone()
    if first_pending is None or int(first_pending["id"]) != item_id:
        return error_response("Эта карточка уже неактивна. Откройте следующий термин.", 409)

    skip_count = int(item["skip_count"] or 0) + 1
    deferred = skip_count == 1
    now = utcnow()
    try:
        with db:
            if deferred:
                max_position = db.execute(
                    "SELECT COALESCE(MAX(position), 0) AS n FROM session_items WHERE session_id = ?",
                    (session_id,),
                ).fetchone()["n"]
                updated = db.execute(
                    """
                    UPDATE session_items
                    SET position = ?, skip_count = ?, skipped_at = ?, is_skipped = 1
                    WHERE id = ? AND status = 'pending'
                    """,
                    (int(max_position) + 1, skip_count, now, item_id),
                )
            else:
                updated = db.execute(
                    """
                    UPDATE session_items
                    SET status = 'answered', answer = NULL, result_json = NULL,
                        score = NULL, answered_at = ?, is_skipped = 1,
                        skip_count = ?, skipped_at = ?
                    WHERE id = ? AND status = 'pending'
                    """,
                    (now, skip_count, now, item_id),
                )
            if updated.rowcount != 1:
                raise RuntimeError("item_already_skipped")
            db.execute(
                "UPDATE terms SET last_skipped = 1, last_skipped_at = ? WHERE id = ?",
                (now, item["term_id"]),
            )
    except RuntimeError:
        db.rollback()
        return error_response("Этот термин уже неактивен. Обновите карточку.", 409)
    except sqlite3.Error:
        db.rollback()
        app.logger.exception("Database error while skipping term")
        return error_response("Не удалось сохранить пропуск.", 500)

    pending_count = count_session_items(session_id, "pending")
    question = current_question(session_id) if pending_count else None
    return jsonify(
        {
            "deferred": deferred,
            "is_last": pending_count == 0,
            "answered_count": count_session_items(session_id, "answered"),
            "skipped_count": count_skipped(session_id),
            "pending_count": pending_count,
            "check_mode": session["check_mode"],
            "question": question,
        }
    )


@app.post("/api/sessions/<int:session_id>/finish")
def finish_session(session_id: int):
    session = get_session(session_id)
    if session is None:
        return error_response("Сеанс не найден.", 404)

    db = get_db()
    if session["status"] == "active":
        rows = db.execute(
            "SELECT score FROM session_items "
            "WHERE session_id = ? AND status = 'answered' AND is_skipped = 0",
            (session_id,),
        ).fetchall()
        scores = [float(row["score"]) for row in rows if row["score"] is not None]
        skipped_count = count_skipped(session_id)
        average = round(sum(scores) / len(scores), 1) if scores else None
        now = utcnow()
        try:
            with db:
                db.execute(
                    """
                    UPDATE sessions
                    SET status = 'finished', finished_at = ?, total_answered = ?, average_score = ?
                    WHERE id = ? AND status = 'active'
                    """,
                    (now, len(scores), average, session_id),
                )
                if average is not None:
                    db.execute(
                        "UPDATE topics SET last_score = ?, last_session_at = ? WHERE id = ?",
                        (average, now, session["topic_id"]),
                    )
                elif skipped_count:
                    db.execute(
                        "UPDATE topics SET last_session_at = ? WHERE id = ?",
                        (now, session["topic_id"]),
                    )
        except sqlite3.Error:
            db.rollback()
            return error_response("Не удалось завершить сеанс.", 500)
        session = get_session(session_id)

    return jsonify({"summary": summary_for_session(session)})


@app.get("/api/sessions/<int:session_id>/summary")
def session_summary(session_id: int):
    session = get_session(session_id)
    if session is None:
        return error_response("Сеанс не найден.", 404)
    return jsonify({"summary": summary_for_session(session)})


if __name__ == "__main__":
    port = int(os.environ.get("TERMIN_PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
