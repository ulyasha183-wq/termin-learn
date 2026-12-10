"""Общая логика запроса к LLM и разбора ответа.

Этот модуль одинаков в обеих версиях приложения. Различается только llm.py,
который создаёт клиент OpenAI-совместимого API.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

SYSTEM_PROMPT = (
    "Ты — экзаменатор. Сравни смысл ответа пользователя с эталонным определением. "
    "Верни ТОЛЬКО JSON без markdown-обёртки с полями: covered_parts (массив фрагментов "
    "эталона, покрытых по смыслу), missed_parts (массив фрагментов эталона, не покрытых), "
    "wrong_parts (массив фрагментов ответа пользователя, противоречащих смыслу или лишних), "
    "score (число 0-100 — процент смыслового покрытия эталона). "
    "Не оценивай стиль, орфографию, пунктуацию. Оценивай только смысл."
)


class LLMError(Exception):
    """Ошибка обращения к LLM. http_status используется Flask-маршрутом."""

    def __init__(self, message: str, http_status: int = 502):
        super().__init__(message)
        self.http_status = http_status


def build_messages(definition: str, answer: str) -> list[dict[str, str]]:
    user_prompt = (
        "Эталонное определение:\n"
        "<<<\n"
        f"{definition}\n"
        ">>>\n\n"
        "Ответ пользователя:\n"
        "<<<\n"
        f"{answer}\n"
        ">>>\n\n"
        "Сравни только смысл. Верни JSON-объект ровно с полями "
        "covered_parts, missed_parts, wrong_parts, score. "
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


def _extract_json(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        raise LLMError(
            "Модель вернула пустой ответ вместо JSON. Попробуйте отправить ответ ещё раз."
        )

    text = raw.strip().lstrip("\ufeff")

    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()

    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value

    raise LLMError(
        "Модель вернула ответ не в формате JSON. Термин не засчитан — нажмите «Повторить»."
    )


def _clean_parts(value: Any, field_name: str) -> list[str]:
    if not isinstance(value, list):
        raise LLMError(
            f"Модель вернула некорректное поле {field_name}. Нажмите «Повторить»."
        )
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise LLMError(
                f"Модель вернула некорректное поле {field_name}. Нажмите «Повторить»."
            )
        cleaned = item.strip()
        if cleaned and cleaned not in result:
            result.append(cleaned[:2000])
    return result


def parse_evaluation(raw: str) -> dict[str, Any]:
    data = _extract_json(raw)
    required = ("covered_parts", "missed_parts", "wrong_parts", "score")
    missing = [key for key in required if key not in data]
    if missing:
        raise LLMError(
            "В ответе модели нет обязательных полей. Термин не засчитан — нажмите «Повторить»."
        )

    covered = _clean_parts(data["covered_parts"], "covered_parts")
    missed = _clean_parts(data["missed_parts"], "missed_parts")
    wrong = _clean_parts(data["wrong_parts"], "wrong_parts")

    score_raw = data["score"]
    if isinstance(score_raw, bool) or not isinstance(score_raw, (int, float)):
        raise LLMError(
            "Модель вернула некорректный score. Термин не засчитан — нажмите «Повторить»."
        )
    score = float(score_raw)
    if not math.isfinite(score):
        raise LLMError(
            "Модель вернула некорректный score. Термин не засчитан — нажмите «Повторить»."
        )
    score = max(0.0, min(100.0, score))
    if score.is_integer():
        score = int(score)

    return {
        "covered_parts": covered,
        "missed_parts": missed,
        "wrong_parts": wrong,
        "score": score,
    }


def dumps_result(evaluation: dict[str, Any]) -> str:
    return json.dumps(evaluation, ensure_ascii=False)
