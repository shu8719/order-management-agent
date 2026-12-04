"""営業日（土日と日本の祝日を除く。設計書11.5）。"""

from datetime import date

import pytest

from juhacchu.pipeline.business_days import add_business_days, is_business_day


@pytest.mark.parametrize(
    ("start", "days", "expected"),
    [
        # 平日から
        (date(2026, 12, 7), 0, date(2026, 12, 7)),  # 月 + 0 は当日
        (date(2026, 12, 7), 3, date(2026, 12, 10)),  # 月 + 3 → 木
        # 週末をまたぐ
        (date(2026, 12, 4), 1, date(2026, 12, 7)),  # 金 + 1 → 月
        (date(2026, 12, 3), 5, date(2026, 12, 10)),  # 木 + 5 → 翌週の木
        # 休みの日から: 0 は次の営業日、1 は「翌営業日」
        (date(2026, 12, 5), 0, date(2026, 12, 7)),  # 土 + 0 → 月
        (date(2026, 12, 5), 1, date(2026, 12, 7)),  # 土 + 1 → 月
        (date(2026, 12, 6), 2, date(2026, 12, 8)),  # 日 + 2 → 火
        # 祝日
        (date(2026, 11, 20), 1, date(2026, 11, 24)),  # 金 + 1、月曜は勤労感謝の日 → 火
        (date(2026, 11, 23), 0, date(2026, 11, 24)),  # 祝日 + 0 → 翌日
        (date(2027, 1, 8), 1, date(2027, 1, 12)),  # 月曜が成人の日
        (date(2026, 5, 1), 1, date(2026, 5, 7)),  # 憲法記念日（日）の振替休日 5/6 まで休み
        # 年末年始（元日だけが祝日。会社ごとの休業日は扱わない）
        (date(2026, 12, 30), 1, date(2026, 12, 31)),
        (date(2026, 12, 30), 2, date(2027, 1, 4)),  # 元日（金）・土・日を飛ばす
        (date(2026, 12, 31), 0, date(2026, 12, 31)),
    ],
)
def test_add_business_days(start: date, days: int, expected: date) -> None:
    assert add_business_days(start, days) == expected


def test_is_business_day() -> None:
    assert is_business_day(date(2026, 12, 4))  # 金
    assert not is_business_day(date(2026, 12, 5))  # 土
    assert not is_business_day(date(2026, 12, 6))  # 日
    assert not is_business_day(date(2027, 1, 1))  # 元日


def test_negative_days_are_rejected() -> None:
    with pytest.raises(ValueError, match="days"):
        add_business_days(date(2026, 12, 4), -1)
