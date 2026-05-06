from __future__ import annotations

from bs4 import BeautifulSoup


def extract_tables(html: str) -> list[list[dict[str, str]]]:
    soup = BeautifulSoup(html, "html.parser")
    tables: list[list[dict[str, str]]] = []
    for table in soup.find_all("table"):
        headers = [
            cell.get_text(" ", strip=True)
            for cell in table.find_all("th")
        ]
        rows: list[dict[str, str]] = []
        for tr in table.find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td")]
            if not cells:
                continue
            if headers and len(headers) >= len(cells):
                rows.append(_zip_headers(headers, cells))
            else:
                rows.append({str(index): value for index, value in enumerate(cells)})
        if rows:
            tables.append(rows)
    return tables


def _zip_headers(headers: list[str], cells: list[str]) -> dict[str, str]:
    seen: dict[str, int] = {}
    row: dict[str, str] = {}
    for header, cell in zip(headers, cells, strict=False):
        seen[header] = seen.get(header, 0) + 1
        key = header if seen[header] == 1 else f"{header} {seen[header]}"
        row[key] = cell
    return row
