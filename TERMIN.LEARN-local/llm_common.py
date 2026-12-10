"""Промпт и разбор компактного ответа локальной LLM.

Модель возвращает только score, missed и wrong. Покрытые части эталона
вычисляются на бэкенде, чтобы сократить вывод и ускорить проверку.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

SYSTEM_PROMPT = (
    "Ты — экзаменатор. Сравни смысл ответа пользователя с эталонным определением. "
    "Верни ТОЛЬКО JSON без markdown-обёртки с полями: "
    "score (число 0-100 — процент смыслового покрытия эталона), "
    "missed (короткий массив ключевых слов или фраз эталона, не покрытых по смыслу; "
    "не более 5 элементов), "
    "wrong (короткий массив фрагментов ответа пользователя, противоречащих смыслу "
    "или лишних; не более 5 элементов). "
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
        "Верни JSON-объект ровно с полями score, missed, wrong. "
        "В missed и wrong используй короткие дословные фрагменты текста. "
        "Если пропусков или лишнего нет, верни пустые массивы. "
        "Только смысл, без оценки стиля и орфографии."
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


def _clean_parts(value: Any, field_name: str, limit: int = 5) -> list[str]:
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
            result.append(cleaned[:500])
        if len(result) >= limit:
            break
    return result


def covered_parts_from_missed(reference: str, missed: list[str]) -> list[str]:
    """Считает покрытые части эталона как текст вне найденных missed-фрагментов."""
    source = str(reference or "")
    if not source.strip():
        return []
    if not missed:
        return [source]

    lower = source.lower()
    intervals: list[tuple[int, int]] = []
    for fragment in missed:
        needle = fragment.strip().lower()
        if not needle:
            continue
        start = 0
        while start <= len(lower) - len(needle):
            position = lower.find(needle, start)
            if position < 0:
                break
            intervals.append((position, position + len(fragment)))
            start = position + max(1, len(needle))

    if not intervals:
        # Модель дала не дословные фрагменты: не подсвечиваем весь эталон зелёным.
        return []

    intervals.sort()
    merged: list[tuple[int, int]] = []
    for start, end in intervals:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    parts: list[str] = []
    cursor = 0
    for start, end in merged:
        if start > cursor:
            part = source[cursor:start].strip()
            if part and any(character.isalnum() for character in part):
                parts.append(part)
        cursor = max(cursor, end)
    if cursor < len(source):
        part = source[cursor:].strip()
        if part and any(character.isalnum() for character in part):
            parts.append(part)
    return parts


def _parse_score(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LLMError(
            "Модель вернула некорректный score. Термин не засчитан — нажмите «Повторить»."
        )
    score = float(value)
    if not math.isfinite(score):
        raise LLMError(
            "Модель вернула некорректный score. Термин не засчитан — нажмите «Повторить»."
        )
    score = max(0.0, min(100.0, score))
    return int(score) if score.is_integer() else score


def parse_evaluation(raw: str, reference: str) -> dict[str, Any]:
    data = _extract_json(raw)

    if "score" not in data:
        raise LLMError(
            "В ответе модели нет поля score. Термин не засчитан — нажмите «Повторить»."
        )
    missed_raw = data.get("missed", data.get("missed_parts"))
    wrong_raw = data.get("wrong", data.get("wrong_parts"))
    if missed_raw is None or wrong_raw is None:
        raise LLMError(
            "В ответе модели нет полей missed и wrong. Термин не засчитан — "
            "нажмите «Повторить»."
        )

    missed = _clean_parts(missed_raw, "missed")
    wrong = _clean_parts(wrong_raw, "wrong")
    score = _parse_score(data["score"])
    covered = covered_parts_from_missed(reference, missed)

    return {
        "covered_parts": covered,
        "missed_parts": missed,
        "wrong_parts": wrong,
        "score": score,
    }


def dumps_result(evaluation: dict[str, Any]) -> str:
    return json.dumps(evaluation, ensure_ascii=False)
