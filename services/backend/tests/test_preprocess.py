"""前処理（傾きの補正・コントラスト・縮小）。"""

import io

import cv2
import numpy as np
from PIL import Image

from juhacchu.pipeline.preprocess import MAX_SIDE, estimate_skew, preprocess_page


def _text_page(width: int = 1200, height: int = 1600, angle: float = 0.0) -> bytes:
    page = np.full((height, width), 255, np.uint8)
    for row in range(12):
        y = 200 + row * 90
        cv2.putText(page, f"ITEM {row:03d} 1234567890 ABCDEFG", (150, y), 0, 1.6, 0, 3)
    if angle:
        m = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
        page = cv2.warpAffine(page, m, (width, height), borderValue=255)
    ok, buf = cv2.imencode(".png", page)
    assert ok
    return buf.tobytes()


def _gray(png: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(png)) as im:
        return np.asarray(im.convert("L"))


def test_deskews_rotated_text() -> None:
    rotated = _text_page(angle=5.0)
    assert abs(estimate_skew(_gray(rotated))) > 4.0
    fixed = preprocess_page(rotated)
    assert abs(estimate_skew(_gray(fixed))) < 0.5


def test_deskews_rotated_the_other_way() -> None:
    fixed = preprocess_page(_text_page(angle=-7.0))
    assert abs(estimate_skew(_gray(fixed))) < 0.5


def test_leaves_straight_page_untouched_angle() -> None:
    straight = _text_page()
    assert abs(estimate_skew(_gray(straight))) < 0.5
    out = preprocess_page(straight)
    assert abs(estimate_skew(_gray(out))) < 0.5
    assert Image.open(io.BytesIO(out)).size == (1200, 1600)


def test_does_not_rotate_beyond_15_degrees() -> None:
    steep = _text_page(angle=25.0)
    before = estimate_skew(_gray(steep))
    after = estimate_skew(_gray(preprocess_page(steep)))
    assert abs(after - before) < 0.5


def test_downscales_long_side() -> None:
    out = preprocess_page(_text_page(width=2400, height=4000))
    assert Image.open(io.BytesIO(out)).size == (1800, 3000)
    assert MAX_SIDE == 3000


def test_returns_png_grayscale() -> None:
    with Image.open(io.BytesIO(preprocess_page(_text_page()))) as im:
        assert im.format == "PNG"
        assert im.mode == "L"
