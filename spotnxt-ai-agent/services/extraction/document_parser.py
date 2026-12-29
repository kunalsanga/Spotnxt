# services/extraction/document_parser.py
"""
Universal Document Parser

Handles all supported file types and returns a unified ParsedDocument object.
The raw_text field is always populated regardless of file type, 
making it ready for LLM consumption.

Supported formats:
- .pdf  → PyMuPDF
- .csv  → stdlib csv
- .xlsx → openpyxl
- .xls  → openpyxl
- .docx → python-docx
- .txt  → stdlib open
- .json → stdlib json
"""

import csv
import io
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Output Model
# ---------------------------------------------------------------------------

@dataclass
class ParsedDocument:
    filename: str
    file_type: str                       # "pdf" | "csv" | "xlsx" | "docx" | "txt" | "json" | "unknown"
    raw_text: str                        # Unified text — always present, ready for LLM
    structured_data: Optional[Any]       # List[Dict] for CSV/XLSX, raw dict for JSON
    metadata: Dict[str, Any]             # Page count, sheet names, row count, etc.
    parse_error: Optional[str] = None    # Set if parsing failed (partial or total)

    def is_usable(self) -> bool:
        """Returns True if we have enough text content to pass to an LLM."""
        return bool(self.raw_text and self.raw_text.strip())


# ---------------------------------------------------------------------------
# File Type Detection
# ---------------------------------------------------------------------------

EXTENSION_MAP = {
    "pdf":  "pdf",
    "csv":  "csv",
    "xlsx": "xlsx",
    "xls":  "xlsx",
    "docx": "docx",
    "doc":  "docx",
    "txt":  "txt",
    "json": "json",
    "jpg":  "image",
    "jpeg": "image",
    "png":  "image",
    "webp": "image",
}

ALLOWED_EXTENSIONS = set(EXTENSION_MAP.keys())

MIME_TO_EXT = {
    "application/pdf":     "pdf",
    "text/csv":            "csv",
    "application/vnd.ms-excel": "xlsx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/plain":          "txt",
    "application/json":    "json",
    "image/jpeg":          "image",
    "image/png":           "image",
    "image/webp":          "image",
}


def _detect_file_type(filename: str, content_type: Optional[str] = None) -> str:
    """
    Detect file type from extension, with MIME type as fallback.
    Returns a canonical type string or 'unknown'.
    """
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in EXTENSION_MAP:
        return EXTENSION_MAP[ext]
    if content_type and content_type in MIME_TO_EXT:
        return MIME_TO_EXT[content_type]
    return "unknown"


# ---------------------------------------------------------------------------
# Individual Parsers
# ---------------------------------------------------------------------------

def _parse_pdf(file_bytes: bytes, filename: str) -> ParsedDocument:
    """Extract all text from all pages of a PDF using PyMuPDF."""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        pages_text: List[str] = []
        for page_num, page in enumerate(doc, start=1):
            text = page.get_text("text")
            if text.strip():
                pages_text.append(f"[Page {page_num}]\n{text.strip()}")

        raw_text = "\n\n".join(pages_text) if pages_text else ""
        metadata = {
            "page_count": len(doc),
            "author": doc.metadata.get("author", ""),
            "title": doc.metadata.get("title", ""),
        }
        doc.close()

        if not raw_text:
            return ParsedDocument(
                filename=filename, file_type="pdf",
                raw_text="", structured_data=None,
                metadata=metadata,
                parse_error="PDF appears to be empty or image-only (no extractable text)."
            )

        return ParsedDocument(
            filename=filename, file_type="pdf",
            raw_text=raw_text, structured_data=None,
            metadata=metadata
        )
    except ImportError:
        return ParsedDocument(
            filename=filename, file_type="pdf",
            raw_text="", structured_data=None, metadata={},
            parse_error="PyMuPDF (fitz) not installed. Run: pip install pymupdf"
        )
    except Exception as e:
        logger.error(f"[DocumentParser] PDF parse failed: {e}", exc_info=True)
        return ParsedDocument(
            filename=filename, file_type="pdf",
            raw_text="", structured_data=None, metadata={},
            parse_error=f"Could not read PDF: {str(e)}"
        )


def _parse_csv(file_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse CSV and convert to a readable Markdown-style table."""
    try:
        content = file_bytes.decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(content))
        rows = list(reader)
        headers = reader.fieldnames or []

        if not rows:
            return ParsedDocument(
                filename=filename, file_type="csv",
                raw_text="(Empty CSV file)", structured_data=[],
                metadata={"row_count": 0, "columns": headers}
            )

        # Build Markdown table string for LLM readability
        lines = ["| " + " | ".join(str(h) for h in headers) + " |"]
        lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        for row in rows[:500]:  # Cap at 500 rows for LLM context safety
            lines.append("| " + " | ".join(str(row.get(h, "")) for h in headers) + " |")

        raw_text = f"CSV file: {filename}\nColumns: {', '.join(headers)}\nRow count: {len(rows)}\n\n"
        raw_text += "\n".join(lines)

        if len(rows) > 500:
            raw_text += f"\n\n[Note: Only first 500 of {len(rows)} rows shown.]"

        return ParsedDocument(
            filename=filename, file_type="csv",
            raw_text=raw_text, structured_data=rows,
            metadata={"row_count": len(rows), "columns": list(headers)}
        )
    except Exception as e:
        logger.error(f"[DocumentParser] CSV parse failed: {e}", exc_info=True)
        return ParsedDocument(
            filename=filename, file_type="csv",
            raw_text="", structured_data=None, metadata={},
            parse_error=f"Could not read CSV: {str(e)}"
        )


def _parse_xlsx(file_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse Excel workbook, extract all sheets as readable text."""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        all_text_parts: List[str] = []
        all_structured: Dict[str, List] = {}

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                continue

            headers = [str(h) if h is not None else "" for h in rows[0]]
            data_rows = rows[1:501]  # Cap at 500 data rows

            # Build markdown table
            lines = [f"### Sheet: {sheet_name}"]
            lines.append("| " + " | ".join(headers) + " |")
            lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
            for row in data_rows:
                lines.append("| " + " | ".join(str(v) if v is not None else "" for v in row) + " |")

            if len(rows) - 1 > 500:
                lines.append(f"\n[Note: Only first 500 of {len(rows)-1} rows shown.]")

            all_text_parts.append("\n".join(lines))
            all_structured[sheet_name] = [
                dict(zip(headers, [str(v) if v is not None else "" for v in row]))
                for row in data_rows
            ]

        raw_text = f"Excel file: {filename}\nSheets: {', '.join(wb.sheetnames)}\n\n"
        raw_text += "\n\n".join(all_text_parts)
        wb.close()

        return ParsedDocument(
            filename=filename, file_type="xlsx",
            raw_text=raw_text, structured_data=all_structured,
            metadata={"sheet_names": wb.sheetnames}
        )
    except ImportError:
        return ParsedDocument(
            filename=filename, file_type="xlsx",
            raw_text="", structured_data=None, metadata={},
            parse_error="openpyxl not installed. Run: pip install openpyxl"
        )
    except Exception as e:
        logger.error(f"[DocumentParser] XLSX parse failed: {e}", exc_info=True)
        return ParsedDocument(
            filename=filename, file_type="xlsx",
            raw_text="", structured_data=None, metadata={},
            parse_error=f"Could not read Excel file: {str(e)}"
        )


def _parse_docx(file_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse Word document — extract paragraphs and tables."""
    try:
        from docx import Document
        doc = Document(io.BytesIO(file_bytes))
        text_parts: List[str] = []

        # Extract paragraphs (headings + body)
        for para in doc.paragraphs:
            if para.text.strip():
                prefix = ""
                if para.style.name.startswith("Heading"):
                    level = para.style.name.split(" ")[-1]
                    prefix = "#" * int(level) + " " if level.isdigit() else "## "
                text_parts.append(f"{prefix}{para.text.strip()}")

        # Extract tables
        for i, table in enumerate(doc.tables, start=1):
            text_parts.append(f"\n[Table {i}]")
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                text_parts.append("| " + " | ".join(cells) + " |")

        raw_text = "\n".join(text_parts) if text_parts else "(Empty document)"
        metadata = {
            "paragraph_count": len(doc.paragraphs),
            "table_count": len(doc.tables),
        }

        return ParsedDocument(
            filename=filename, file_type="docx",
            raw_text=raw_text, structured_data=None,
            metadata=metadata
        )
    except ImportError:
        return ParsedDocument(
            filename=filename, file_type="docx",
            raw_text="", structured_data=None, metadata={},
            parse_error="python-docx not installed. Run: pip install python-docx"
        )
    except Exception as e:
        logger.error(f"[DocumentParser] DOCX parse failed: {e}", exc_info=True)
        return ParsedDocument(
            filename=filename, file_type="docx",
            raw_text="", structured_data=None, metadata={},
            parse_error=f"Could not read Word document: {str(e)}"
        )


def _parse_txt(file_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse plain text file."""
    try:
        content = file_bytes.decode("utf-8", errors="replace")
        return ParsedDocument(
            filename=filename, file_type="txt",
            raw_text=content.strip(), structured_data=None,
            metadata={"char_count": len(content), "line_count": content.count("\n")}
        )
    except Exception as e:
        return ParsedDocument(
            filename=filename, file_type="txt",
            raw_text="", structured_data=None, metadata={},
            parse_error=f"Could not read text file: {str(e)}"
        )


def _parse_image(file_bytes: bytes, filename: str) -> ParsedDocument:
    """
    Handle uploaded images. 
    Note: Real OCR/Vision analysis happens in the document_intelligence service.
    This parser just identifies it and provides a placeholder raw_text.
    """
    import base64
    b64_data = base64.b64encode(file_bytes).decode('utf-8')
    
    return ParsedDocument(
        filename=filename, 
        file_type="image",
        raw_text=f"[IMAGE_UPLOADED: {filename}]", 
        structured_data=None, 
        metadata={"image_b64": b64_data, "file_size": len(file_bytes)}
    )


def _parse_json(file_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse JSON file and pretty-print for LLM consumption."""
    try:
        content = file_bytes.decode("utf-8", errors="replace")
        data = json.loads(content)
        raw_text = f"JSON file: {filename}\n\n{json.dumps(data, indent=2, ensure_ascii=False)}"
        return ParsedDocument(
            filename=filename, file_type="json",
            raw_text=raw_text, structured_data=data,
            metadata={"top_level_keys": list(data.keys()) if isinstance(data, dict) else f"list of {len(data)} items"}
        )
    except json.JSONDecodeError as e:
        return ParsedDocument(
            filename=filename, file_type="json",
            raw_text="", structured_data=None, metadata={},
            parse_error=f"Invalid JSON: {str(e)}"
        )
    except Exception as e:
        return ParsedDocument(
            filename=filename, file_type="json",
            raw_text="", structured_data=None, metadata={},
            parse_error=f"Could not read JSON file: {str(e)}"
        )


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------

def parse_document(
    file_bytes: bytes,
    filename: str,
    content_type: Optional[str] = None
) -> ParsedDocument:
    """
    Universal document parser.
    
    Detects file type and routes to the appropriate parser.
    Always returns a ParsedDocument — never raises exceptions.
    Any errors are captured in ParsedDocument.parse_error.
    
    Args:
        file_bytes:   Raw bytes of the uploaded file.
        filename:     Original filename (used for extension detection).
        content_type: MIME type from HTTP header (optional, used as fallback).
    
    Returns:
        ParsedDocument with raw_text always populated (even if empty on error).
    """
    file_type = _detect_file_type(filename, content_type)
    logger.info(f"[DocumentParser] Parsing '{filename}' as type='{file_type}'")

    parsers = {
        "pdf":     _parse_pdf,
        "csv":     _parse_csv,
        "xlsx":    _parse_xlsx,
        "docx":    _parse_docx,
        "txt":     _parse_txt,
        "json":    _parse_json,
        "image":   _parse_image,
    }

    parser_fn = parsers.get(file_type)
    if parser_fn:
        return parser_fn(file_bytes, filename)

    # Unsupported type
    logger.warning(f"[DocumentParser] Unsupported file type for '{filename}'")
    return ParsedDocument(
        filename=filename, file_type="unknown",
        raw_text="", structured_data=None, metadata={},
        parse_error=(
            f"File type not supported. "
            f"Supported formats: {', '.join(sorted(ALLOWED_EXTENSIONS))}. "
            f"Please convert your file and try again."
        )
    )
