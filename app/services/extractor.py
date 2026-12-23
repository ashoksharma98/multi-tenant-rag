import io
from dataclasses import dataclass

from pypdf import PdfReader


class UnsupportedFileTypeError(ValueError):
    """Raised for a file type we don't know how to extract text from."""


@dataclass(frozen=True)
class ExtractedPage:
    number: int | None  # 1-based position in the PDF; None for formats without pages
    text: str

    def is_usable(self, min_pdf_chars: int) -> bool:
        """Only letters and digits count, so dotted lines and rules don't."""
        required = 1 if self.number is None else min_pdf_chars
        return sum(c.isalnum() for c in self.text) >= required


class DocumentExtractor:
    """Extracts text content from various file formats."""

    @staticmethod
    def extract_pages(file_bytes: bytes, file_type: str) -> list[ExtractedPage]:
        """One entry per PDF page, including empty ones; a single entry for text files."""
        file_type = file_type.lower()

        if file_type in ["text/plain", "txt", "md", "text/markdown"]:
            text = file_bytes.decode("utf-8", errors="ignore")
            return [ExtractedPage(None, _clean(text))]

        elif file_type in ["application/pdf", "pdf"]:
            return DocumentExtractor._extract_pdf(file_bytes)

        else:
            raise UnsupportedFileTypeError(
                f"Unsupported file type: {file_type}. Supported types: PDF, TXT, MD."
            )

    @staticmethod
    def _extract_pdf(file_bytes: bytes) -> list[ExtractedPage]:
        try:
            reader = PdfReader(io.BytesIO(file_bytes))
            return [
                ExtractedPage(number, _clean(page.extract_text() or ""))
                for number, page in enumerate(reader.pages, start=1)
            ]
        except Exception as e:
            raise ValueError(f"Failed to extract PDF contents: {str(e)}") from e


def _clean(text: str) -> str:
    # Postgres text columns reject NUL, which some PDFs contain.
    return text.replace("\x00", "")
