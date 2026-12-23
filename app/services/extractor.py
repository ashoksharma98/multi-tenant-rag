import io

from pypdf import PdfReader


class UnsupportedFileTypeError(ValueError):
    """Raised for a file type we don't know how to extract text from."""


class DocumentExtractor:
    """Extracts text content from various file formats."""

    @staticmethod
    def extract_text(file_bytes: bytes, file_type: str) -> str:
        file_type = file_type.lower()

        if file_type in ["text/plain", "txt", "md", "text/markdown"]:
            return file_bytes.decode("utf-8", errors="ignore")

        elif file_type in ["application/pdf", "pdf"]:
            return DocumentExtractor._extract_pdf(file_bytes)

        else:
            raise UnsupportedFileTypeError(
                f"Unsupported file type: {file_type}. Supported types: PDF, TXT, MD."
            )

    @staticmethod
    def _extract_pdf(file_bytes: bytes) -> str:
        try:
            pdf_file = io.BytesIO(file_bytes)
            reader = PdfReader(pdf_file)
            extracted_text = []

            for _, page in enumerate(reader.pages):
                text = page.extract_text()
                if text:
                    extracted_text.append(text)

            full_text = "\n\n".join(extracted_text).strip()

            if not full_text:
                raise ValueError("PDF contains no extractable text.")

            return full_text

        except Exception as e:
            raise ValueError(f"Failed to extract PDF contents: {str(e)}") from e
