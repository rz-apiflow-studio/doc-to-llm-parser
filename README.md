# PDF Text Extractor & Office to Markdown (MCP)

[![Glama MCP Server](https://glama.ai/mcp/servers/rz-apiflow-studio/doc-to-llm-parser/badge)](https://glama.ai/mcp/servers/rz-apiflow-studio/doc-to-llm-parser)
[![Glama MCP Connector](https://glama.ai/mcp/connectors/io.github.rz-apiflow-studio/doc-to-llm-parser/badges/score.svg)](https://glama.ai/mcp/connectors/io.github.rz-apiflow-studio/doc-to-llm-parser)

Convert **PDF**, **DOCX**, **PPTX**, **XLSX**, **CSV**, **HTML**, **TXT**, and **Markdown** documents into clean, token-efficient **LLM-ready Markdown**, **structured JSON tables**, and **RAG-ready chunks** — in **Batch mode** or real-time **Standby HTTP & MCP (Model Context Protocol)** mode.

Engineered to run reliably inside **512 MB RAM** with zero Tesseract/OCR bloat, built-in **SSRF protection**, and **no document parse fee on scanned PDFs or errors**.

---

## One-Click MCP Install (No API Key Needed — OAuth)

Connect this **Apify Hosted Remote MCP Server** directly to your AI coding assistant or agent with zero manual token setup (OAuth sign-in via Apify):

[![Install in Cursor](https://img.shields.io/badge/Install%20in-Cursor-000000?style=for-the-badge&logo=cursor&logoColor=white)](cursor://anysphere.cursor-deeplink/mcp/install?name=doc-to-llm-parser&config=eyJ1cmwiOiJodHRwczovL21jcC5hcGlmeS5jb20%2FdG9vbHM9YXBpZmxvdy1zdHVkaW8vZG9jLXRvLWxsbS1wYXJzZXIifQ%3D%3D)
[![Install in VS Code](https://img.shields.io/badge/Install%20in-VS%20Code-007ACC?style=for-the-badge&logo=visualstudiocode&logoColor=white)](vscode:mcp/install?%7B%22name%22%3A%22doc-to-llm-parser%22%2C%22type%22%3A%22http%22%2C%22url%22%3A%22https%3A%2F%2Fmcp.apify.com%3Ftools%3Dapiflow-studio%2Fdoc-to-llm-parser%22%7D)
[![Run on Apify Store](https://img.shields.io/badge/Run%20on-Apify%20Store-00C271?style=for-the-badge&logo=apify&logoColor=white)](https://apify.com/apiflow-studio/doc-to-llm-parser)

- **Apify Hosted Remote MCP URL**: `https://mcp.apify.com?tools=apiflow-studio/doc-to-llm-parser`
- **Apify Store**: [https://apify.com/apiflow-studio/doc-to-llm-parser](https://apify.com/apiflow-studio/doc-to-llm-parser)

---

## Key Features

- **Multi-Format Document Intelligence**:
  - **PDF** (`pymupdf` / `fitz`): Fast, page-by-page text and table extraction up to 300 pages per file.
  - **Word (`DOCX`)**: Preserves headings (`#`–`######`), lists, paragraphs, and inline tables in exact document order.
  - **PowerPoint (`PPTX`)**: Extracts slide titles, bullet hierarchies, embedded tables, and **Speaker Notes**.
  - **Excel (`XLSX`)**: Memory-safe streaming (`read_only=True, data_only=True`) across all worksheets.
  - **Web & Data (`CSV`, `HTML`, `TXT`, `MD`)**: Strips `<script>`/`<style>` noise, extracts HTML/CSV tables into structured JSON + GFM Markdown.
- **Dual Input Modes**: Pass public **HTTP/HTTPS URLs** or inline **Base64** payloads (raw or Data URI).
- **Structured Tables + RAG Chunking**:
  - Every table is returned both as clean GFM Markdown and structured JSON (`headers` + `rows` + `location`).
  - Optional boundary-aware **RAG chunking** with configurable `chunkSize` and `chunkOverlap` plus `estimatedTokens`.
- **Dual Runtime: Batch + Standby HTTP / MCP**:
  - **Batch Mode**: Process lists of URLs and Base64 files into an Apify Dataset.
  - **Standby Mode**: Ultra-fast cold start HTTP API (`GET /health`, `POST /parse`) and **MCP JSON-RPC 2.0** (`POST /mcp` exposing the `parse_document` tool) for Claude Desktop, Cursor, LangChain, CrewAI, and custom AI agents.
- **Zero-Surprise Scanned PDF Fallback**:
  - Automatically detects scanned/image-only PDFs (average `< 30` extractable characters/page with embedded images).
  - Returns `status: "warning_scanned_pdf"` and `isScannedPdf: true` with a clear explanation — and **charges $0 for `document-parsed`**.
  - Need OCR for scanned pages, receipts, invoices, or QR/barcodes? Use our lightweight companion Actor: **[Image OCR, Receipt/Invoice & QR/Barcode Extractor MCP](https://apify.com/apiflow-studio/image-ocr-mcp)**.

---

## Security & Privacy

- **Built-in SSRF Protection**: Blocks non-HTTP(S) schemes (`file://`, `ftp://`, etc.), loopback (`127.0.0.1`, `::1`), RFC 1918 private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), CGNAT (`100.64.0.0/10`), and cloud metadata endpoints (`169.254.169.254`), including across HTTP redirect chains.
- **Strict Resource Caps**: Streaming downloads hard-capped at **50 MB** per file and **300 pages** per PDF to prevent OOM crashes.
- **Ephemeral Processing**: Files are processed in temporary storage and immediately deleted after parsing. No documents are logged or retained by third-party AI APIs.

---

## Input Example (Batch Mode)

```json
{
  "urls": [
    "https://example.com/quarterly-report.pdf",
    "https://example.com/financials.xlsx"
  ],
  "files": [
    {
      "filename": "notes.md",
      "base64": "IyBIZWxsbyBMTUcKClRoaXMgaXMgYSB0ZXN0Lg=="
    }
  ],
  "extractTables": true,
  "enableChunking": true,
  "chunkSize": 1000,
  "chunkOverlap": 200,
  "maxPages": 300
}
```

## Output Example

```json
{
  "source": "https://example.com/quarterly-report.pdf",
  "filename": "quarterly-report.pdf",
  "status": "ok",
  "format": "pdf",
  "markdown": "## Page 1\n\nQuarterly Revenue Summary...",
  "tables": [
    {
      "index": 0,
      "location": "page 1",
      "headers": ["Quarter", "Revenue", "Growth"],
      "rows": [
        ["Q1", "$1.2M", "+18%"],
        ["Q2", "$1.5M", "+25%"]
      ]
    }
  ],
  "chunks": [
    {
      "index": 0,
      "text": "## Page 1\n\nQuarterly Revenue Summary...",
      "charCount": 412,
      "estimatedTokens": 103
    }
  ],
  "metadata": {
    "format": "pdf",
    "pages": 4,
    "charCount": 412,
    "estimatedTokens": 103,
    "tableCount": 1,
    "chunkCount": 1,
    "isScannedPdf": false,
    "warnings": [],
    "processingMs": 28
  },
  "error": null
}
```

---

## Standby HTTP & MCP Usage

When running in **Apify Standby Mode**, the Actor exposes:

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/health` | `GET` | Health check (`{"status": "ok"}`) |
| `/parse` | `POST` | Direct JSON API for parsing a URL or Base64 file |
| `/mcp` | `POST` | MCP JSON-RPC 2.0 endpoint (`initialize`, `tools/list`, `tools/call`) |

### MCP Tool Call Example (`POST /mcp`)

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {
    "name": "parse_document",
    "arguments": {
      "url": "https://example.com/report.pdf",
      "enableChunking": true,
      "chunkSize": 1000,
      "chunkOverlap": 200
    }
  }
}
```

---

## Transparent Pay-Per-Event (PPE) Pricing

This Actor uses Apify's transparent **Pay-Per-Event** model with automatic Bronze, Silver, and Gold+ tier discounts:

1. **`apify-actor-start`**: `$0.00005` per Actor run startup (volume discounts down to `$0.000035`).
2. **`document-parsed`**: `$0.005` per successfully parsed **text-extractable** document (includes up to 20 pages; tier discounts down to `$0.0035`).
3. **`extra-pages`**: `$0.003` per additional 20-page block for PDFs exceeding 20 pages (`ceil((pages - 20) / 20)`; tier discounts down to `$0.0021`).
4. **No Document Parse Fee on Scanned PDFs or Errors**:
   - **Scanned / image-only PDFs** (`status: "warning_scanned_pdf"`): **$0** `document-parsed` fee.
   - **Failed / corrupted / encrypted / empty files**: **$0** `document-parsed` fee.
