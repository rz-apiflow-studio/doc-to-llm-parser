"""Parsers for CSV, HTML, TXT, and Markdown documents."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..models import (
    MAX_CSV_ROWS,
    ParseOptions,
    RawParseOutput,
    normalize_markdown,
    render_markdown_table,
)


def _read_text_safe(file_path: Path) -> str:
    raw = file_path.read_bytes()
    if not raw:
        return ""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_csv(file_path: Path, options: ParseOptions) -> RawParseOutput:
    """Parse CSV into clean Markdown table and structured JSON table."""
    text = _read_text_safe(file_path)
    if not text.strip():
        return RawParseOutput(
            fmt="csv",
            markdown="",
            tables=[],
            pages=1,
            warnings=["CSV file is empty."],
            status="warning_empty",
        )

    warnings: list[str] = []
    dialect: Any = csv.excel
    try:
        sample = text[:4096]
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(io.StringIO(text), dialect=dialect)
    rows_data: list[list[str]] = []
    for idx, row in enumerate(reader):
        if idx >= MAX_CSV_ROWS:
            warnings.append(f"CSV exceeded {MAX_CSV_ROWS} rows and was truncated.")
            break
        cleaned = [" ".join(cell.split()) for cell in row]
        if any(cleaned):
            rows_data.append(cleaned)

    if not rows_data:
        return RawParseOutput(
            fmt="csv",
            markdown="",
            tables=[],
            pages=1,
            warnings=["CSV file contains no data rows."],
            status="warning_empty",
        )

    max_cols = max(len(r) for r in rows_data)
    normalized = [r + [""] * (max_cols - len(r)) for r in rows_data]
    headers = normalized[0]
    body = normalized[1:]

    tables: list[dict[str, Any]] = []
    if options.extract_tables:
        tables.append(
            {
                "index": 0,
                "location": "csv",
                "headers": headers,
                "rows": body,
            }
        )

    md_tbl = render_markdown_table(headers, body)
    return RawParseOutput(
        fmt="csv",
        markdown=normalize_markdown(md_tbl),
        tables=tables,
        pages=1,
        warnings=warnings,
        status="ok",
    )


def _extract_html_table(table_tag: Tag) -> tuple[list[str], list[list[str]]]:
    rows_data: list[list[str]] = []
    for tr in table_tag.find_all("tr"):
        cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all(["th", "td"])]
        if any(cells):
            rows_data.append(cells)
    if not rows_data:
        return [], []
    max_cols = max(len(r) for r in rows_data)
    normalized = [r + [""] * (max_cols - len(r)) for r in rows_data]
    return normalized[0], normalized[1:]


def parse_html(file_path: Path, options: ParseOptions) -> RawParseOutput:
    """Parse HTML into clean LLM Markdown and structured JSON tables using html.parser."""
    text = _read_text_safe(file_path)
    if not text.strip():
        return RawParseOutput(
            fmt="html",
            markdown="",
            tables=[],
            pages=1,
            warnings=["HTML file is empty."],
            status="warning_empty",
        )

    soup = BeautifulSoup(text, "html.parser")
    for noise in soup(["script", "style", "noscript", "svg", "iframe", "template"]):
        noise.decompose()

    tables: list[dict[str, Any]] = []
    md_parts: list[str] = []

    title_tag = soup.find("title")
    title_text = title_tag.get_text(" ", strip=True) if title_tag else ""

    root = soup.body if soup.body else soup

    def walk(node: Tag) -> None:
        for child in node.children:
            if not isinstance(child, Tag):
                continue
            name = (child.name or "").lower()
            if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
                level = int(name[1])
                heading_txt = " ".join(child.get_text(" ", strip=True).split())
                if heading_txt:
                    md_parts.append(f"{'#' * level} {heading_txt}")
            elif name == "p":
                p_txt = " ".join(child.get_text(" ", strip=True).split())
                if p_txt:
                    md_parts.append(p_txt)
            elif name == "pre":
                code_txt = child.get_text()
                if code_txt.strip():
                    md_parts.append(f"```\n{code_txt.strip()}\n```")
            elif name in ("ul", "ol"):
                items: list[str] = []
                for idx, li in enumerate(child.find_all("li", recursive=False), start=1):
                    li_txt = " ".join(li.get_text(" ", strip=True).split())
                    if li_txt:
                        prefix = f"{idx}. " if name == "ol" else "- "
                        items.append(f"{prefix}{li_txt}")
                if items:
                    md_parts.append("\n".join(items))
            elif name == "table":
                headers, body = _extract_html_table(child)
                if headers or body:
                    if options.extract_tables:
                        tables.append(
                            {
                                "index": len(tables),
                                "location": f"table {len(tables) + 1}",
                                "headers": headers,
                                "rows": body,
                            }
                        )
                    md_tbl = render_markdown_table(headers, body)
                    if md_tbl:
                        md_parts.append(md_tbl)
            elif name == "blockquote":
                q_txt = " ".join(child.get_text(" ", strip=True).split())
                if q_txt:
                    md_parts.append(f"> {q_txt}")
            else:
                walk(child)

    walk(root)

    # Fallback if HTML had bare text inside divs/body without semantic block tags
    if not md_parts:
        fallback = normalize_markdown(root.get_text("\n", strip=True))
        if fallback:
            md_parts.append(fallback)

    if title_text and (not md_parts or not md_parts[0].startswith("# ")):
        md_parts.insert(0, f"# {title_text}")

    final_md = normalize_markdown("\n\n".join(md_parts))
    status = "ok" if final_md or tables else "warning_empty"
    warnings = [] if status == "ok" else ["HTML document contains no extractable text or tables."]

    return RawParseOutput(
        fmt="html",
        markdown=final_md,
        tables=tables,
        pages=1,
        warnings=warnings,
        status=status,
    )


def parse_plain_text(file_path: Path, fmt: str = "txt") -> RawParseOutput:
    """Parse TXT or Markdown files cleanly."""
    text = _read_text_safe(file_path)
    cleaned = normalize_markdown(text)
    if not cleaned:
        return RawParseOutput(
            fmt=fmt,
            markdown="",
            tables=[],
            pages=1,
            warnings=[f"{fmt.upper()} file is empty."],
            status="warning_empty",
        )
    return RawParseOutput(
        fmt=fmt,
        markdown=cleaned,
        tables=[],
        pages=1,
        warnings=[],
        status="ok",
    )
