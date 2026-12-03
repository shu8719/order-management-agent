"""アップロードの検証とページの画像化。形式はファイルの中身で判定し、拡張子は見ない。"""

import io
import math
from dataclasses import dataclass
from typing import Any, Literal

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
from PIL import Image, ImageOps, ImageSequence

Kind = Literal["pdf", "png", "jpeg", "tiff"]
RenderDpi = 200
# 1ページの画素数の上限。これを超える画像は断り、大きなPDFのページは縮めて描く。
MAX_PAGE_PIXELS = 25_000_000
MAX_FRAMES_PROBE = 30
Image.MAX_IMAGE_PIXELS = MAX_PAGE_PIXELS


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
    """全フレームの大きさをヘッダだけで確かめる（画素の読み込みは render_pages で行う）。"""
    try:
        with Image.open(io.BytesIO(data)) as im:
            frames = getattr(im, "n_frames", 1)
            if frames > MAX_FRAMES_PROBE:
                return frames  # ページ数超過で弾かれるので、大きさは見なくてよい
            for i in range(frames):
                im.seek(i)
                if im.width * im.height > MAX_PAGE_PIXELS:
                    raise UploadRejected("image_too_large")
            return frames
    except UploadRejected:
        raise
    except Image.DecompressionBombError:
        raise UploadRejected("image_too_large") from None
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


def _on_white(im: Image.Image) -> Image.Image:
    """透明な部分は白にする（そのまま RGB にすると黒になる）。"""
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(base, rgba).convert("RGB")
    return im.convert("RGB")


def _png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    _on_white(ImageOps.exif_transpose(im)).save(buf, format="PNG")
    return buf.getvalue()


def _render_pdf_page(page: Any) -> bytes:
    width_pt, height_pt = page.get_size()
    scale: Any = min(RenderDpi / 72, math.sqrt(MAX_PAGE_PIXELS / max(width_pt * height_pt, 1.0)))
    return _png(page.render(scale=scale).to_pil())


def render_pages(data: bytes, kind: str) -> list[bytes]:
    """各ページの PNG。PDF は 200dpi 相当（大きすぎるページは 25MP に収める）、TIFF は全フレーム。

    読めないページは UploadRejected にする（500 にしない）。
    """
    try:
        if kind == "pdf":
            doc = pdfium.PdfDocument(data)
            return [_render_pdf_page(page) for page in doc]  # pyright: ignore
        with Image.open(io.BytesIO(data)) as im:
            return [_png(frame) for frame in ImageSequence.Iterator(im)]
    except UploadRejected:
        raise
    except Image.DecompressionBombError:
        raise UploadRejected("image_too_large") from None
    except Exception:
        raise UploadRejected("unreadable_pdf" if kind == "pdf" else "unsupported_type") from None
