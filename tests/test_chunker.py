"""Automated tests for RAG chunking with overlap."""

from __future__ import annotations

from src.chunker import chunk_markdown


def test_rag_chunking_with_overlap() -> None:
    paragraphs = [f"Paragraph {i}: " + ("word " * 40).strip() for i in range(1, 12)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_markdown(text, chunk_size=400, chunk_overlap=80)
    assert len(chunks) >= 3
    for idx, chunk in enumerate(chunks):
        assert chunk["index"] == idx
        assert chunk["charCount"] == len(chunk["text"])
        assert chunk["estimatedTokens"] > 0
        assert chunk["charCount"] <= 400

    # Verify consecutive chunks share overlapping content
    tail = chunks[0]["text"][-40:]
    assert any(word in chunks[1]["text"] for word in tail.split() if len(word) > 3)


def test_rag_chunking_short_and_empty() -> None:
    assert chunk_markdown("", chunk_size=500, chunk_overlap=100) == []
    assert chunk_markdown("   \n\n  ", chunk_size=500, chunk_overlap=100) == []

    single = chunk_markdown("Short LLM document.", chunk_size=500, chunk_overlap=100)
    assert len(single) == 1
    assert single[0]["text"] == "Short LLM document."
