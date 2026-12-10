"""RAG text chunker with boundary-aware splitting and configurable overlap."""

from __future__ import annotations

from typing import Any

from .models import estimate_tokens


def chunk_markdown(
    text: str,
    *,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
) -> list[dict[str, Any]]:
    """Split Markdown text into overlapping chunks suitable for RAG pipelines."""
    if not text or not text.strip():
        return []

    chunk_size = max(100, int(chunk_size))
    chunk_overlap = max(0, min(int(chunk_overlap), chunk_size - 1))

    cleaned = text.strip()
    if len(cleaned) <= chunk_size:
        return [
            {
                "index": 0,
                "text": cleaned,
                "charCount": len(cleaned),
                "estimatedTokens": estimate_tokens(cleaned),
            }
        ]

    chunks: list[dict[str, Any]] = []
    start = 0
    total_len = len(cleaned)
    idx = 0

    while start < total_len:
        end = min(start + chunk_size, total_len)

        # If not at the very end, try to split cleanly at a natural boundary
        if end < total_len:
            window = cleaned[start:end]
            split_pos = -1
            # Prefer paragraph break, then line break, then sentence, then space
            for sep in ("\n\n", "\n", ". ", " "):
                pos = window.rfind(sep)
                if pos > chunk_size // 3:
                    split_pos = start + pos + len(sep)
                    break
            if split_pos != -1:
                end = split_pos

        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(
                {
                    "index": idx,
                    "text": piece,
                    "charCount": len(piece),
                    "estimatedTokens": estimate_tokens(piece),
                }
            )
            idx += 1

        if end >= total_len:
            break

        next_start = max(end - chunk_overlap, start + 1)
        start = next_start

    return chunks
