"""読取の前処理（設計書7.1）: グレースケール化・傾きの補正・コントラストの補正・縮小。"""

from typing import Any

import cv2
import numpy as np

MAX_SIDE = 3000
MIN_SKEW_DEGREES = 0.5
MAX_SKEW_DEGREES = 15.0
SEARCH_DEGREES = 20
SEARCH_SIDE = 1000  # 傾きを探すときの長い辺（速さのため縮める）
SKEW_MARGIN = 1.3  # 0° の点数より 30% 以上高いときだけ、傾いているとみなす


def _shrink(gray: Any, max_side: int) -> Any:
    longest = max(gray.shape[:2])
    if longest <= max_side:
        return gray
    scale = max_side / longest
    size = (round(gray.shape[1] * scale), round(gray.shape[0] * scale))
    return cv2.resize(gray, size, interpolation=cv2.INTER_AREA)  # pyright: ignore


def _row_score(mask: Any, angle: float) -> float:
    h, w = mask.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)  # pyright: ignore
    rotated = cv2.warpAffine(mask, matrix, (w, h), flags=cv2.INTER_LINEAR)  # pyright: ignore
    return float(np.var(rotated.sum(axis=1, dtype=np.float64)))  # pyright: ignore


def estimate_skew(gray: Any) -> float:
    """傾きを直す角度（度、`cv2.getRotationMatrix2D` に渡す向き）。

    文字の画素の行ごとの合計の分散が最大になる角度を、-20°〜20° で粗く（1°）から細かく（0.25°）
    探す。0° の点数を `SKEW_MARGIN` 倍以上は上回らないとき（まばらな帳票など、はっきりしない
    とき）は 0 を返す。範囲を 15° より広げて探すのは、大きく傾いた紙を端の角度に誤って
    当てはめないため。
    """
    small = _shrink(gray, SEARCH_SIDE)
    _, mask = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)  # pyright: ignore
    if int(cv2.countNonZero(mask)) < 10:  # pyright: ignore
        return 0.0
    base = _row_score(mask, 0.0)
    coarse = {
        float(a): _row_score(mask, float(a)) for a in range(-SEARCH_DEGREES, SEARCH_DEGREES + 1)
    }
    centre = max(coarse, key=lambda a: coarse[a])
    fine = {centre + i * 0.25: 0.0 for i in range(-4, 5)}
    for a in fine:
        fine[a] = _row_score(mask, a)
    best = max(fine, key=lambda a: fine[a])
    if fine[best] < base * SKEW_MARGIN:
        return 0.0
    return best


def _rotate(gray: Any, angle: float) -> Any:
    """白で埋めた、回した外接の大きさのキャンバスに回す（角が切れない）。"""
    h, w = gray.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)  # pyright: ignore
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_w = round(h * sin + w * cos)
    new_h = round(h * cos + w * sin)
    matrix[0, 2] += new_w / 2 - w / 2
    matrix[1, 2] += new_h / 2 - h / 2
    return cv2.warpAffine(  # pyright: ignore
        gray,
        matrix,
        (new_w, new_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )


def preprocess_page(png: bytes) -> bytes:
    """ページの PNG を、読み取りやすい PNG（グレースケール）にして返す。

    傾きは 0.5°〜15° のときだけ直す。コントラストは CLAHE。長い辺は 3000px 以下に縮める。
    """
    gray = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)  # pyright: ignore
    if gray is None:
        raise ValueError("page is not a readable image")
    gray = _shrink(gray, MAX_SIDE)
    skew = estimate_skew(gray)
    if MIN_SKEW_DEGREES <= abs(skew) <= MAX_SKEW_DEGREES:
        gray = _shrink(_rotate(gray, skew), MAX_SIDE)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)  # pyright: ignore
    ok, buf = cv2.imencode(".png", gray)  # pyright: ignore
    if not ok:
        raise ValueError("could not encode page")
    return bytes(buf.tobytes())  # pyright: ignore
