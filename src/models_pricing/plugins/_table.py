from __future__ import annotations

import re

from models_pricing.core.html import extract_tables


def extract_html_or_markdown_tables(content: str) -> list[list[dict[str, str]]]:
    tables = extract_tables(content)
    tables.extend(_extract_markdown_tables(content))
    return tables


def _extract_markdown_tables(content: str) -> list[list[dict[str, str]]]:
    lines = [_strip_blockquote(line) for line in content.splitlines()]
    tables: list[list[dict[str, str]]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not _is_table_line(line) or index + 1 >= len(lines) or not _is_separator(lines[index + 1]):
            index += 1
            continue

        headers = _split_row(line)
        index += 2
        rows: list[dict[str, str]] = []
        while index < len(lines) and _is_table_line(lines[index]):
            cells = _split_row(lines[index])
            if cells:
                rows.append(_zip_headers(headers, cells))
            index += 1
        if rows:
            tables.append(rows)
    return tables


def _strip_blockquote(line: str) -> str:
    # Docs generators indent accordion/tab bodies as blockquotes, so a pricing
    # table inside one arrives prefixed with ">" on every line.
    return re.sub(r"^\s*(?:>\s?)+", "", line).strip()


def _is_table_line(line: str) -> bool:
    return "|" in line and len(_split_row(line)) >= 2


def _is_separator(line: str) -> bool:
    cells = _split_row(line)
    return bool(cells) and all(set(cell.replace(" ", "")) <= {"-", ":"} for cell in cells)


def _split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _zip_headers(headers: list[str], cells: list[str]) -> dict[str, str]:
    seen: dict[str, int] = {}
    row: dict[str, str] = {}
    for header, cell in zip(headers, cells, strict=False):
        seen[header] = seen.get(header, 0) + 1
        key = header if seen[header] == 1 else f"{header} {seen[header]}"
        row[key] = cell
    return row
