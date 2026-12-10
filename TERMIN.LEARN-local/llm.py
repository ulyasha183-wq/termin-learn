"""LLM-модуль локальной версии: Ollama через OpenAI-совместимый API."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import openai
import requests
from openai import OpenAI

from llm_common import LLMError, build_messages, dumps_result, parse_evaluation

BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1/")
TAGS_URL = os.environ.get("OLLAMA_TAGS_URL", "http://localhost:11434/api/tags")

DEFAULT_MODEL = "qwen2.5:3b"
MODEL_OPTIONS = [
    {
        "id": "qwen2.5:3b",
        "label": "Qwen2.5 3B — быстрее",
        "size": "~1,9 ГБ",
        "description": (
            "Лучший выбор для компьютера без видеокарты: заметно быстрее 7B, "
            "хорошо понимает короткие определения."
        ),
    },
    {
        "id": "qwen2.5:7b",
        "label": "Qwen2.5 7B — точнее",
        "size": "~4,7 ГБ",
        "description": (
            "Точнее разбирает сложные формулировки и нюансы смысла, "
            "но на CPU работает значительно медленнее."
        ),
    },
]
ALLOWED_MODELS = {item["id"] for item in MODEL_OPTIONS}


def normalize_model(selected_model: str | None = None) -> str:
    if isinstance(selected_model, str):
        candidate = selected_model.strip()
        if candidate in ALLOWED_MODELS:
            return candidate
    return DEFAULT_MODEL


def get_model_options() -> list[dict[str, str]]:
    return [dict(item) for item in MODEL_OPTIONS]


def _find_ollama() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    candidates = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "Ollama" / "ollama.exe")
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        candidates.append(Path(program_files) / "Ollama" / "ollama.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _list_models() -> tuple[bool, list[str]]:
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.get(TAGS_URL, timeout=1.5)
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return False, []
    models: list[str] = []
    for item in payload.get("models", []) if isinstance(payload, dict) else []:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("model")
        if isinstance(name, str) and name:
            models.append(name)
    return True, models


def get_status(_api_key: str = "", selected_model: str | None = None) -> dict[str, Any]:
    model = normalize_model(selected_model)
    binary = _find_ollama()
    running, models = _list_models()
    installed = bool(binary) or running
    model_present = model in models
    if not installed:
        message = (
            "Ollama не найден. Установите его и запустите setup_local.bat. "
            "Скачать: https://ollama.com/download/windows"
        )
    elif not running:
        message = (
            "Ollama установлен, но сервер не отвечает. Запустите Ollama "
            "или выполните setup_local.bat."
        )
    elif not model_present:
        message = (
            f"Модель {model} не загружена. Выполните в терминале: "
            f"ollama pull {model}"
        )
    else:
        message = f"Ollama готов, модель {model} загружена."

    return {
        "kind": "local",
        "label": "Локальная LLM (Ollama)",
        "model": model,
        "default_model": DEFAULT_MODEL,
        "model_options": get_model_options(),
        "endpoint": BASE_URL,
        "installed": installed,
        "running": running,
        "model_present": model_present,
        "models": models,
        "installed_models": models,
        "ready": installed and running and model_present,
        "message": message,
    }


def settings_updates(payload: dict[str, Any]) -> dict[str, str]:
    if "local_model" not in payload:
        return {}
    value = payload.get("local_model")
    if not isinstance(value, str) or value.strip() not in ALLOWED_MODELS:
        raise ValueError("Неизвестная модель для проверки.")
    return {"local_model": value.strip()}


def _friendly_error(exc: Exception, model: str) -> str:
    if isinstance(exc, openai.APITimeoutError):
        return (
            "Локальная модель не ответила вовремя. На CPU это бывает: подождите "
            "и нажмите «Повторить». Если проверка слишком медленная, выберите "
            "модель 3B в настройках."
        )
    if isinstance(exc, openai.APIConnectionError):
        return (
            "Не удалось подключиться к Ollama на localhost:11434. "
            "Проверьте, что Ollama запущен, и нажмите «Повторить»."
        )
    if isinstance(exc, openai.NotFoundError):
        return (
            f"Модель {model} не найдена в Ollama. Выполните в терминале: "
            f"ollama pull {model} — затем нажмите «Повторить»."
        )
    if isinstance(exc, openai.AuthenticationError):
        return "Ollama отклонил подключение. Перезапустите Ollama и попробуйте снова."
    if isinstance(exc, openai.APIStatusError):
        detail = ""
        try:
            body = exc.response.json()
            if isinstance(body, dict):
                detail = str(body.get("error") or body.get("message") or "")
        except Exception:
            detail = ""
        detail = f" ({detail[:200]})" if detail else ""
        return f"Ollama вернул ошибку HTTP {exc.status_code}{detail}. Нажмите «Повторить»."
    return "Не удалось получить оценку от локальной модели. Нажмите «Повторить»."


def evaluate_answer(
    definition: str,
    answer: str,
    _api_key: str = "",
    model: str | None = None,
) -> dict[str, Any]:
    selected_model = normalize_model(model)
    client = OpenAI(
        base_url=BASE_URL,
        api_key="ollama",  # Ollama игнорирует значение ключа
        timeout=180.0,
        max_retries=0,
    )
    try:
        completion = client.chat.completions.create(
            model=selected_model,
            messages=build_messages(definition, answer),
            temperature=0,
            max_tokens=240,
        )
    except Exception as exc:
        raise LLMError(_friendly_error(exc, selected_model), 502) from exc

    if not completion.choices:
        raise LLMError("Модель вернула пустой ответ. Нажмите «Повторить».")
    raw = completion.choices[0].message.content or ""
    return parse_evaluation(raw, definition)
