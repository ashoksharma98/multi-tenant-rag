"""Builds small PDFs for tests, so no binary fixtures or PDF-writing library are needed."""

import io

from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

# A page showing a picture and no text, like a scan.
IMAGE = object()

_IMAGE_STREAM = b"q 400 0 0 400 50 200 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q"


def make_pdf(pages: list[str | object]) -> bytes:
    """One page per item: its text (one line per newline), "" for blank, or IMAGE."""
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for content in pages:
        page = writer.add_blank_page(width=612, height=792)
        stream = StreamObject()
        if isinstance(content, str):
            lines = "".join(
                f"({line.replace('(', '').replace(')', '')}) Tj T* " for line in content.split("\n")
            )
            stream.set_data(f"BT /F1 11 Tf 14 TL 40 750 Td {lines}ET".encode())
        else:
            stream.set_data(_IMAGE_STREAM)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()
