"""tests/fixtures/ のバイナリを作り直す（`uv run python scripts/make_upload_fixtures.py`）。"""

import io
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def pdf_bytes(pages: int) -> bytes:
    doc: Any = pdfium.PdfDocument.new()
    for _ in range(pages):
        doc.new_page(200, 280)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def image(color: str, label: str) -> Image.Image:
    im = Image.new("RGB", (120, 160), color)
    ImageDraw.Draw(im).text((10, 10), label, fill="black")
    return im


def main() -> None:
    OUT.mkdir(exist_ok=True)
    (OUT / "order.pdf").write_bytes(pdf_bytes(1))
    (OUT / "two_pages.pdf").write_bytes(pdf_bytes(2))
    image("white", "png").save(OUT / "order.png")
    image("white", "p1").save(
        OUT / "order.tiff",
        save_all=True,
        compression="tiff_lzw",
        append_images=[image("yellow", "p2")],
    )
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_bytes(1))))
    w.encrypt("secret")
    with (OUT / "encrypted.pdf").open("wb") as f:
        w.write(f)
    (OUT / "broken.pdf").write_bytes(b"%PDF-1.7\n1 0 obj\n<< /Broken")
    (OUT / "not_image.txt").write_text("this is not a purchase order\n")


if __name__ == "__main__":
    main()
