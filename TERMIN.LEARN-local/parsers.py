"""Парсинг загруженных файлов: DOCX, XLSX и CSV.

Модуль не зависит от Flask и базы данных, поэтому его легко тестировать отдельно.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from docx import Document
from openpyxl import load_workbook

SUPPORTED_EXTENSIONS = {".docx", ".xlsx", ".csv"}
SUPPORTED_EXTENSIONS_LABEL = ".docx, .xlsx, .csv"

DELIMITER_RE = re.compile(r"\s*[—–]\s*|\s+-\s*|\s*-\s+")
HEADER_WORDS = {
    "термин",
    "термины",
    "слово",
    "слова",
    "понятие",
    "понятия",
    "term",
    "terms",
    "word",
    "words",
    "concept",
    "concepts",
}


class ParseError(Exception):
    """Понятная пользователю ошибка разбора файла."""


def split_term_line(line: str):
    """Делит строку по первому тире, не трогая последующие тире."""
    match = DELIMITER_RE.search(line)
    if match is None:
        # Резервный вариант для записи без пробелов: «Термин-определение».
        match = re.search(r"-", line)
    if match is None:
        return None
    term = line[: match.start()].strip(" \t\u00a0")
    definition = line[match.end() :].strip(" \t\u00a0")
    if not term or not definition:
        return None
    return term, definition


def parse_docx_terms(document: Document):
    terms: list[tuple[str, str]] = []
    bad_lines: list[int] = []
    line_number = 0

    for paragraph in document.paragraphs:
        text = paragraph.text.replace("\ufeff", "").replace("\xa0", " ")
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            line_number += 1
            parsed = split_term_line(line)
            if parsed is None:
                bad_lines.append(line_number)
                continue
            terms.append(parsed)

    return terms, bad_lines


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).replace("\ufeff", "").replace("\xa0", " ").strip()


def _normalize_header(value: str) -> str:
    normalized = value.strip().lower().replace("ё", "е")
    return re.sub(r"[^0-9a-zа-я]+", "", normalized)


def _is_header_row(term: str) -> bool:
    return _normalize_header(term) in HEADER_WORDS


def _table_rows_to_terms(rows) -> list[tuple[str, str]]:
    prepared: list[tuple[int, str, str]] = []
    for row_number, row in enumerate(rows, start=1):
        values = list(row) if row is not None else []
        term = _cell_text(values[0]) if len(values) > 0 else ""
        definition = _cell_text(values[1]) if len(values) > 1 else ""
        if not term and not definition:
            continue
        prepared.append((row_number, term, definition))

    if prepared and _is_header_row(prepared[0][1]):
        prepared = prepared[1:]

    terms: list[tuple[str, str]] = []
    bad_rows: list[int] = []
    for row_number, term, definition in prepared:
        if not term or not definition:
            bad_rows.append(row_number)
            continue
        terms.append((term, definition))

    if bad_rows:
        shown = ", ".join(str(number) for number in bad_rows[:8])
        suffix = "…" if len(bad_rows) > 8 else ""
        raise ParseError(
            "Не удалось разобрать строки таблицы: "
            f"{shown}{suffix}. В первом столбце должен быть термин, "
            "во втором — определение."
        )
    return terms


def _decode_csv(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise ParseError("Не удалось прочитать CSV: неподдерживаемая кодировка.") from exc

    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError(
        "Не удалось прочитать CSV. Сохраните файл в кодировке UTF-8 или Windows-1251."
    )


def parse_csv_terms(raw: bytes) -> list[tuple[str, str]]:
    text = _decode_csv(raw)
    if not text.strip():
        return []

    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;")
        delimiter = dialect.delimiter
    except csv.Error:
        first_line = next((line for line in text.splitlines() if line.strip()), "")
        delimiter = ";" if first_line.count(";") > first_line.count(",") else ","

    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        return _table_rows_to_terms(reader)
    except csv.Error as exc:
        raise ParseError(
            "Не удалось прочитать CSV. Проверьте, что файл не повреждён и разделитель — «,» или «;»."
        ) from exc


def parse_xlsx_terms(raw: bytes) -> list[tuple[str, str]]:
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:
        raise ParseError(
            "Не удалось прочитать файл Excel. Убедитесь, что это корректный .xlsx."
        ) from exc
    try:
        sheet = workbook.active
        if sheet is None:
            return []
        return _table_rows_to_terms(sheet.iter_rows(values_only=True))
    finally:
        workbook.close()


def parse_docx_bytes(raw: bytes) -> list[tuple[str, str]]:
    try:
        document = Document(io.BytesIO(raw))
    except Exception as exc:
        raise ParseError(
            "Не удалось прочитать документ Word. Убедитесь, что это корректный файл .docx."
        ) from exc

    terms, bad_lines = parse_docx_terms(document)
    if bad_lines:
        shown = ", ".join(str(number) for number in bad_lines[:8])
        suffix = "…" if len(bad_lines) > 8 else ""
        raise ParseError(
            "Не удалось разобрать строки: "
            f"{shown}{suffix}. Нужен формат «Термин — определение», "
            "каждый термин с новой строки."
        )
    return terms


def parse_upload(filename: str, raw: bytes) -> list[tuple[str, str]]:
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ParseError(
            f"Поддерживаются файлы {SUPPORTED_EXTENSIONS_LABEL}. "
            "Загрузите документ Word, таблицу Excel или CSV."
        )
    if extension == ".docx":
        return parse_docx_bytes(raw)
    if extension == ".xlsx":
        return parse_xlsx_terms(raw)
    return parse_csv_terms(raw)
