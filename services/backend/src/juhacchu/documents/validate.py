"""アップロードの検証とページの画像化。形式はファイルの中身で判定し、拡張子は見ない。"""

import io
from dataclasses import dataclass
from typing import Any, Literal

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
from PIL import Image, ImageSequence

Kind = Literal["pdf", "png", "jpeg", "tiff"]
RenderDpi = 200


class UploadRejected(Exception):  # noqa: N818
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class DetectedFile:
    kind: Kind
    page_count: int


def _sniff(data: bytes) -> Kind | None:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    return None


def _pdf_page_count(data: bytes) -> int:
    try:
        return len(pdfium.PdfDocument(data))
    except Exception:  # 暗号化・破損は pdfium が例外にする
        raise UploadRejected("unreadable_pdf") from None


def _image_page_count(data: bytes) -> int:
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            return getattr(im, "n_frames", 1)
    except Exception:
        raise UploadRejected("unsupported_type") from None


def validate_upload(
    data: bytes, *, max_bytes: int = 20 * 1024 * 1024, max_pages: int = 30
) -> DetectedFile:
    if not data:
        raise UploadRejected("empty")
    if len(data) > max_bytes:
        raise UploadRejected("too_large")
    kind = _sniff(data)
    if kind is None:
        raise UploadRejected("unsupported_type")
    pages = _pdf_page_count(data) if kind == "pdf" else _image_page_count(data)
    if pages < 1:
        raise UploadRejected("unreadable_pdf" if kind == "pdf" else "unsupported_type")
    if pages > max_pages:
        raise UploadRejected("too_many_pages")
    return DetectedFile(kind, pages)


def _png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def render_pages(data: bytes, kind: str) -> list[bytes]:
    """各ページの PNG。PDF は 200dpi 相当、TIFF は全フレーム。"""
    if kind == "pdf":
        doc = pdfium.PdfDocument(data)
        scale: Any = RenderDpi / 72
        return [_png(page.render(scale=scale).to_pil()) for page in doc]  # pyright: ignore
    with Image.open(io.BytesIO(data)) as im:
        return [_png(frame) for frame in ImageSequence.Iterator(im)]
