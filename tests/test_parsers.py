from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

from docx import Document
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "TERMIN.LEARN-local"))

from parsers import ParseError, parse_upload  # noqa: E402


def docx_bytes(lines: list[str]) -> bytes:
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def xlsx_bytes(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class ParserTests(unittest.TestCase):
    def test_docx_first_dash_and_hyphen_in_term(self):
        terms = parse_upload(
            "terms.docx",
            docx_bytes(
                [
                    "Клетка — основная структурная единица живого.",
                    "Фотосинтез — процесс — с дополнительным тире.",
                    "Термин-гибрид — определение с дефисом.",
                    "Митохондрия - органелла, дающая энергию.",
                ]
            ),
        )
        self.assertEqual(len(terms), 4)
        self.assertEqual(terms[0][0], "Клетка")
        self.assertEqual(terms[1][1].count("—"), 1)
        self.assertEqual(terms[2][0], "Термин-гибрид")
        self.assertEqual(terms[3][0], "Митохондрия")

    def test_xlsx_header_is_skipped(self):
        terms = parse_upload(
            "terms.xlsx",
            xlsx_bytes(
                [
                    ["Термин", "Определение"],
                    ["Клетка", "Основная единица живого."],
                    ["Ядро", "Хранит наследственную информацию."],
                ]
            ),
        )
        self.assertEqual(terms, [("Клетка", "Основная единица живого."), ("Ядро", "Хранит наследственную информацию.")])

    def test_xlsx_without_header(self):
        terms = parse_upload(
            "terms.xlsx",
            xlsx_bytes([["Ядро", "Хранит ДНК."], ["Рибосома", "Синтезирует белок."]]),
        )
        self.assertEqual(len(terms), 2)
        self.assertEqual(terms[0][0], "Ядро")

    def test_csv_delimiters_and_encoding(self):
        comma = "Термин,Определение\n\"Клетка, основная\",Единица живого.\n".encode("utf-8")
        self.assertEqual(parse_upload("terms.csv", comma)[0][0], "Клетка, основная")

        semicolon = "Термин;Определение\nЯдро;Хранит ДНК.\n".encode("cp1251")
        self.assertEqual(parse_upload("terms.csv", semicolon), [("Ядро", "Хранит ДНК.")])

    def test_bad_table_row_reports_line(self):
        raw = xlsx_bytes([["Термин", "Определение"], ["Ядро", None]])
        with self.assertRaises(ParseError) as context:
            parse_upload("bad.xlsx", raw)
        self.assertIn("2", str(context.exception))

    def test_unsupported_extension(self):
        with self.assertRaises(ParseError):
            parse_upload("terms.txt", b"test")


if __name__ == "__main__":
    unittest.main()
