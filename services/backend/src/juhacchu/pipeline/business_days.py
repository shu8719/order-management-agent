"""営業日: 土日と日本の祝日（`jpholiday`。振替休日・国民の休日を含む）を除いた日（設計書11.5）。

会社ごとの休業日（年末年始の休み等）は扱わない（判断）。日付は日本時間の日付を渡すこと。
"""

from datetime import date, timedelta

import jpholiday


def is_business_day(day: date) -> bool:
    return day.weekday() < 5 and not jpholiday.is_holiday(day)


def add_business_days(start: date, days: int) -> date:
    """`start` から `days` 営業日後の日。

    `days = 0` は `start`（休みなら次の営業日）。1 以上は、`start` の翌日から営業日を数える
    （`start` が休みでも同じ。土曜の 1 営業日後は月曜で、「翌営業日」と同じ）。
    """
    if days < 0:
        raise ValueError(f"days must be >= 0: {days}")
    day = start
    if days == 0:
        while not is_business_day(day):
            day += timedelta(days=1)
        return day
    counted = 0
    while counted < days:
        day += timedelta(days=1)
        if is_business_day(day):
            counted += 1
    return day
