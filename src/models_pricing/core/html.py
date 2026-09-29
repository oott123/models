from __future__ import annotations

from bs4 import BeautifulSoup, Tag


def extract_tables(html: str) -> list[list[dict[str, str]]]:
    soup = BeautifulSoup(html, "html.parser")
    tables: list[list[dict[str, str]]] = []
    for table in soup.find_all("table"):
        headers = [
            cell.get_text(" ", strip=True)
            for cell in table.find_all("th")
        ]
        rows: list[dict[str, str]] = []
        pending_rowspans: dict[int, tuple[int, str]] = {}
        for tr in table.find_all("tr"):
            cells = _row_cells(tr, pending_rowspans)
            if not cells:
                continue
            if headers and len(headers) >= len(cells):
                rows.append(_zip_headers(headers, cells))
            else:
                rows.append({str(index): value for index, value in enumerate(cells)})
        if rows:
            tables.append(rows)
    return tables


def _row_cells(tr: Tag, pending_rowspans: dict[int, tuple[int, str]]) -> list[str]:
    """Cell texts for one row, replaying `rowspan` values into the rows they cover."""
    cells = tr.find_all("td")
    if not cells and (tr.find_all("th") or not pending_rowspans):
        # Header rows carry `th`; a row without cells of its own is skipped only
        # when no rowspan covers it.
        return []

    values: list[str] = []
    remaining_cells = iter(cells)
    cell = next(remaining_cells, None)
    column = 0
    while cell is not None or any(pending_column >= column for pending_column in pending_rowspans):
        pending = pending_rowspans.get(column)
        if pending is not None:
            rows_left, value = pending
            if rows_left <= 1:
                del pending_rowspans[column]
            else:
                pending_rowspans[column] = (rows_left - 1, value)
            values.append(value)
            column += 1
            continue

        value = cell.get_text(" ", strip=True)
        values.append(value)
        rowspan = _span(cell.get("rowspan"))
        if rowspan > 1:
            pending_rowspans[column] = (rowspan - 1, value)
        column += 1
        cell = next(remaining_cells, None)

    return values


def _span(value: object) -> int:
    try:
        return max(int(str(value)), 1)
    except ValueError:
        return 1


def _zip_headers(headers: list[str], cells: list[str]) -> dict[str, str]:
    seen: dict[str, int] = {}
    row: dict[str, str] = {}
    for header, cell in zip(headers, cells, strict=False):
        seen[header] = seen.get(header, 0) + 1
        key = header if seen[header] == 1 else f"{header} {seen[header]}"
        row[key] = cell
    return row
