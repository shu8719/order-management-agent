"""読取の前処理（設計書7.1）: グレースケール化・傾きの補正・コントラストの補正・縮小。"""

from typing import Any

import cv2
import numpy as np

MAX_SIDE = 3000
MIN_SKEW_DEGREES = 0.5
MAX_SKEW_DEGREES = 15.0


def estimate_skew(gray: Any) -> float:
    """文字の画素を囲む最小の回転長方形の傾き（度、-45〜45）。文字が無ければ 0。"""
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)  # pyright: ignore
    points = cv2.findNonZero(mask)  # pyright: ignore
    if points is None or len(points) < 10:  # pyright: ignore
        return 0.0
    angle = float(cv2.minAreaRect(points)[2])  # pyright: ignore
    angle %= 90.0
    return angle - 90.0 if angle > 45.0 else angle


def _rotate(gray: Any, angle: float) -> Any:
    h, w = gray.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)  # pyright: ignore
    return cv2.warpAffine(  # pyright: ignore
        gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=255
    )


def preprocess_page(png: bytes) -> bytes:
    """ページの PNG を、読み取りやすい PNG（グレースケール）にして返す。

    傾きは 0.5°〜15° のときだけ直す。コントラストは CLAHE。長い辺は 3000px 以下に縮める。
    """
    gray = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)  # pyright: ignore
    if gray is None:
        raise ValueError("page is not a readable image")
    skew = estimate_skew(gray)
    if MIN_SKEW_DEGREES <= abs(skew) <= MAX_SKEW_DEGREES:
        gray = _rotate(gray, skew)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)  # pyright: ignore
    longest = max(gray.shape[:2])
    if longest > MAX_SIDE:
        scale = MAX_SIDE / longest
        gray = cv2.resize(  # pyright: ignore
            gray,
            (round(gray.shape[1] * scale), round(gray.shape[0] * scale)),
            interpolation=cv2.INTER_AREA,
        )
    ok, buf = cv2.imencode(".png", gray)  # pyright: ignore
    if not ok:
        raise ValueError("could not encode page")
    return bytes(buf.tobytes())  # pyright: ignore
