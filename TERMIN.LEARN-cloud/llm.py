"""LLM-модуль облачной версии: DeepSeek через OpenAI-совместимый API."""

from __future__ import annotations

import os
from typing import Any

import openai
from openai import OpenAI

from llm_common import LLMError, build_messages, dumps_result, parse_evaluation

BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
FALLBACK_MODEL = os.environ.get("DEEPSEEK_FALLBACK_MODEL", "deepseek-chat")


def get_status(api_key: str = "") -> dict[str, Any]:
    has_key = bool(api_key and api_key.strip())
    hint = ""
    if has_key:
        key = api_key.strip()
        if len(key) >= 10:
            hint = f"{key[:3]}…{key[-4:]}"
        else:
            hint = "ключ сохранён"
    return {
        "kind": "cloud",
        "label": "Облачная LLM (DeepSeek)",
        "model": MODEL,
        "fallback_model": FALLBACK_MODEL,
        "base_url": BASE_URL,
        "has_key": has_key,
        "key_hint": hint,
        "ready": has_key,
        "message": (
            "API Key сохранён. Проверка выполняется при первом ответе."
            if has_key
            else "Укажите DeepSeek API Key, чтобы проверять ответы."
        ),
    }


def settings_updates(payload: dict[str, Any]) -> dict[str, str]:
    updates: dict[str, str] = {}
    if payload.get("clear_api_key") is True:
        updates["deepseek_api_key"] = ""
        return updates

    if "api_key" in payload:
        raw = payload.get("api_key")
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            raise ValueError("API Key должен быть строкой.")
        key = raw.strip()
        if not key:
            # Пустое поле означает «не менять сохранённый ключ».
            return updates
        if len(key) > 500:
            raise ValueError("API Key выглядит слишком длинным.")
        if not key.startswith("sk-"):
            raise ValueError(
                "API Key DeepSeek обычно начинается с «sk-». Проверьте ключ и попробуйте снова."
            )
        updates["deepseek_api_key"] = key
    return updates


def _is_model_error(exc: Exception) -> bool:
    if isinstance(exc, openai.NotFoundError):
        return True
    if isinstance(exc, openai.BadRequestError):
        text = str(exc).lower()
        return "model" in text and (
            "not exist" in text
            or "not found" in text
            or "invalid" in text
            or "unsupported" in text
        )
    return False


def _friendly_error(exc: Exception) -> str:
    if isinstance(exc, openai.AuthenticationError):
        return (
            "DeepSeek отклонил API Key. Проверьте ключ в настройках и сохраните его заново."
        )
    if isinstance(exc, openai.RateLimitError):
        return "DeepSeek временно ограничил частоту запросов. Подождите и нажмите «Повторить»."
    if isinstance(exc, openai.APITimeoutError):
        return "DeepSeek не ответил вовремя. Проверьте интернет и нажмите «Повторить»."
    if isinstance(exc, openai.APIConnectionError):
        return "Нет соединения с api.deepseek.com. Проверьте интернет и нажмите «Повторить»."
    if isinstance(exc, openai.APIStatusError):
        if exc.status_code == 402:
            return (
                "На балансе DeepSeek недостаточно средств. Пополните баланс на "
                "platform.deepseek.com и нажмите «Повторить»."
            )
        if exc.status_code == 401:
            return "DeepSeek отклонил API Key. Проверьте ключ в настройках."
        if exc.status_code == 429:
            return "DeepSeek временно ограничил частоту запросов. Подождите и нажмите «Повторить»."
        return (
            f"DeepSeek вернул ошибку HTTP {exc.status_code}. "
            "Проверьте ключ, баланс и подключение к интернету."
        )
    return "Не удалось получить оценку от DeepSeek. Нажмите «Повторить»."


def _request(client: OpenAI, model: str, definition: str, answer: str) -> str:
    completion = client.chat.completions.create(
        model=model,
        messages=build_messages(definition, answer),
        temperature=0,
        max_tokens=700,
    )
    if not completion.choices:
        raise LLMError("DeepSeek вернул пустой ответ. Нажмите «Повторить».")
    return completion.choices[0].message.content or ""


def evaluate_answer(definition: str, answer: str, api_key: str = "") -> dict[str, Any]:
    key = (api_key or "").strip()
    if not key:
        raise LLMError(
            "DeepSeek API Key не указан. Откройте «Настройки» и сохраните ключ.", 400
        )

    client = OpenAI(
        base_url=BASE_URL,
        api_key=key,
        timeout=60.0,
        max_retries=0,
    )
    try:
        try:
            raw = _request(client, MODEL, definition, answer)
        except Exception as exc:
            # Если провайдер уже переименовал deepseek-flash, используем
            # документированную модель deepseek-chat. Ключ и баланс те же.
            if FALLBACK_MODEL and FALLBACK_MODEL != MODEL and _is_model_error(exc):
                raw = _request(client, FALLBACK_MODEL, definition, answer)
            else:
                raise
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(_friendly_error(exc), 502) from exc

    return parse_evaluation(raw)
