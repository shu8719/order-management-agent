"""読取の前処理（設計書7.1）: グレースケール化・傾きの補正・コントラストの補正・縮小。"""

import math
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


def skew_search(gray: Any) -> tuple[float, float]:
    """点数が最大の角度（度、`cv2.getRotationMatrix2D` に渡す向き）と、その点数が 0° の点数の
    何倍か。文字の画素がほとんど無ければ (0, 1)。

    点数は文字の画素の行ごとの合計の分散。-20°〜20° を粗く（1°）から細かく（0.25°）探す。範囲を
    15° より広げて探すのは、大きく傾いた紙を端の角度に誤って当てはめないため。倍率は 1 以上
    （0° も探す角度に入るため）。
    """
    small = _shrink(gray, SEARCH_SIDE)
    _, mask = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)  # pyright: ignore
    if int(cv2.countNonZero(mask)) < 10:  # pyright: ignore
        return 0.0, 1.0
    base = _row_score(mask, 0.0)
    coarse = {
        float(a): _row_score(mask, float(a)) for a in range(-SEARCH_DEGREES, SEARCH_DEGREES + 1)
    }
    centre = max(coarse, key=lambda a: coarse[a])
    fine = {centre + i * 0.25: 0.0 for i in range(-4, 5)}
    for a in fine:
        fine[a] = _row_score(mask, a)
    best = max(fine, key=lambda a: fine[a])
    return best, (fine[best] / base if base > 0 else math.inf)


def estimate_skew(gray: Any, margin: float = SKEW_MARGIN) -> float:
    """傾きを直す角度（度、`cv2.getRotationMatrix2D` に渡す向き。正は反時計回りに回して直す）。

    `skew_search` の角度。0° の点数を `margin` 倍以上は上回らないとき（まばらな帳票など、
    はっきりしないとき）は 0 を返す。
    """
    best, ratio = skew_search(gray)
    return best if ratio >= margin else 0.0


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


def page_gray(png: bytes) -> Any:
    """ページの PNG をグレースケールにし、長い辺を `MAX_SIDE` 以下に縮める（傾きを探す前の形）。"""
    gray = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)  # pyright: ignore
    if gray is None:
        raise ValueError("page is not a readable image")
    return _shrink(gray, MAX_SIDE)


def applies(skew: float) -> bool:
    """推定した角度で実際に回すか（0.5°〜15° のときだけ）。"""
    return MIN_SKEW_DEGREES <= abs(skew) <= MAX_SKEW_DEGREES


def preprocess_page(png: bytes) -> bytes:
    """ページの PNG を、読み取りやすい PNG（グレースケール）にして返す。

    傾きは 0.5°〜15° のときだけ直す。コントラストは CLAHE。長い辺は 3000px 以下に縮める。
    """
    gray = page_gray(png)
    skew = estimate_skew(gray)
    if applies(skew):
        gray = _shrink(_rotate(gray, skew), MAX_SIDE)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)  # pyright: ignore
    ok, buf = cv2.imencode(".png", gray)  # pyright: ignore
    if not ok:
        raise ValueError("could not encode page")
    return bytes(buf.tobytes())  # pyright: ignore
