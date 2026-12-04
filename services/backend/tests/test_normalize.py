"""品番・品名の正規化（照合係の「表記ゆれの正規化」。設計書7.1）。"""

import pytest

from juhacchu.pipeline.normalize import normalize_code, normalize_name


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("Ｐ－１００１", "P-1001", id="fullwidth"),
        pytest.param("p-1001", "P-1001", id="lowercase"),
        pytest.param(" P - 1001 ", "P-1001", id="spaces"),
        pytest.param("P　1001", "P1001", id="ideographic_space"),
        pytest.param("P\t-\n1001", "P-1001", id="tabs_newlines"),
        pytest.param("ｂｌｔ－ｍ８", "BLT-M8", id="fullwidth_letters"),
        pytest.param("", "", id="empty"),
    ],
)
def test_normalize_code(raw: str, expected: str) -> None:
    assert normalize_code(raw) == expected


@pytest.mark.parametrize("dash", ["‐", "-", "‒", "–", "—", "―", "−", "ｰ", "ー"])
def test_normalize_code_unifies_dash_variants(dash: str) -> None:
    assert normalize_code(f"P{dash}1001") == "P-1001"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("六角ボルト　Ｍ８ｘ３０", "六角ボルト M8X30", id="fullwidth_and_ideographic"),
        pytest.param("  六角ボルト   M8x30  ", "六角ボルト M8X30", id="collapse_and_trim"),
        pytest.param("ｽﾃﾝﾚｽﾜｯｼｬｰ M8", "ステンレスワッシャー M8", id="halfwidth_kana"),
        pytest.param("ベアリング\t6204zz", "ベアリング 6204ZZ", id="tab_and_lowercase"),
        # 品名の長音（ー）は品番の記号ではないのでそのまま
        pytest.param("ワッシャー", "ワッシャー", id="keeps_long_vowel"),
        pytest.param("", "", id="empty"),
    ],
)
def test_normalize_name(raw: str, expected: str) -> None:
    assert normalize_name(raw) == expected
