"""品番・品名の表記ゆれの正規化。

照合係の「完全一致 → 表記ゆれの正規化 → ベクトル検索」の2つ目（設計書7.1）。
"""

import re
import unicodedata

# 品番の中のハイフンの仲間（‐ - ‒ – — ― − ｰ ー）。長音（ー・ｰ）も品番では区切りとして書かれる。
DASHES = "\u2010\u002d\u2012\u2013\u2014\u2015\u2212\uff70\u30fc"
_DASHES = re.compile("[" + "".join(re.escape(c) for c in DASHES) + "]")
_SPACES = re.compile(r"\s+")


def normalize_code(s: str) -> str:
    """品番: NFKC、英字は大文字、空白はすべて除き、ハイフンの仲間を `-` にそろえる。"""
    s = unicodedata.normalize("NFKC", s).upper()
    s = _SPACES.sub("", s)
    return _DASHES.sub("-", s)


def normalize_name(s: str) -> str:
    """品名: NFKC、空白を1つにまとめて前後を除き、英字は大文字。"""
    s = unicodedata.normalize("NFKC", s).upper()
    return _SPACES.sub(" ", s).strip()
