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


def _form_page(variant: int, angle: float = 0.0) -> np.ndarray:
    """まばらな帳票風: 見出し・右上の注文番号・短い明細2〜4行・広い余白（variant で変える）。"""
    rng = np.random.default_rng(variant)
    page = np.full((1600, 1200), 255, np.uint8)
    cv2.putText(page, "PURCHASE ORDER", (80 + 20 * variant, 120), 0, 1.6, 0, 3)
    cv2.putText(page, f"NO. {1000 + variant}", (880, 60), 0, 1.0, 0, 2)
    for i in range(2 + variant % 3):
        y = 400 + i * int(rng.integers(70, 120))
        cv2.putText(page, f"BOLT M{4 + i} x {10 * (i + 1)}", (100, y), 0, 1.0, 0, 2)
        cv2.putText(page, str(int(rng.integers(10, 999))), (900, y), 0, 1.0, 0, 2)
    if angle:
        m = cv2.getRotationMatrix2D((600, 800), angle, 1.0)
        page = cv2.warpAffine(page, m, (1200, 1600), borderValue=255)
    return page


def _png(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def test_sparse_straight_forms_stay_unrotated() -> None:
    for variant in range(12):
        src = _form_page(variant)
        out = _gray(preprocess_page(_png(src)))
        assert out.shape == src.shape, variant
        # 回っていなければ、右上の注文番号の位置に文字が残り、傾きも 0 のまま
        assert (out[30:80, 880:1100] < 128).sum() > 100, variant
        assert abs(estimate_skew(out)) < 0.5, variant


def test_sparse_forms_are_deskewed() -> None:
    for variant, angle in ((1, 4.0), (2, -6.0), (3, 8.0)):
        out = preprocess_page(_png(_form_page(variant, angle)))
        assert abs(estimate_skew(_gray(out))) < 0.5, (variant, angle)


def test_rotation_does_not_crop_corner_text() -> None:
    src = np.full((1000, 1400), 255, np.uint8)
    cv2.putText(src, "NO. 12345", (1000, 50), 0, 1.2, 0, 3)
    for y in range(200, 900, 80):
        cv2.putText(src, "BOLT M8 x 100 PCS", (80, y), 0, 1.2, 0, 3)
    m = cv2.getRotationMatrix2D((700, 500), 6.0, 1.0)
    # 回して欠けない余白付きの画像を作る（元画像の文字は全部写っている）
    pad = cv2.copyMakeBorder(src, 200, 200, 200, 200, cv2.BORDER_CONSTANT, value=255)
    m = cv2.getRotationMatrix2D((900, 700), 6.0, 1.0)
    skewed = cv2.warpAffine(pad, m, (1800, 1400), borderValue=255)
    dark_before = int((skewed < 128).sum())
    out = _gray(preprocess_page(_png(skewed)))
    assert abs(estimate_skew(out)) < 0.5
    assert abs(int((out < 128).sum()) - dark_before) < dark_before * 0.15
