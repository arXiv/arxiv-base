"""Unit tests for :mod:`arxiv.submission.arxiv_localtime`.

These tests encode the arXiv submission-timing *business rules*, not just the
current code. The workflow question they answer is: "If I submit a paper now,
when does it freeze, when is it announced, and when is the announcement after
that if I miss the deadline?"

Two things drive the design:

* **"now" is always injected.** None of the functions under test are allowed
  to be tested against the real wall clock -- results would drift day to day.
  Every test passes an explicit ``datetime``.

* **Boundaries are the point.** The interesting behaviour lives at the edges:
  the exact freeze second (14:00:00), the exact publish second (20:00:00), the
  Friday/Saturday/Sunday seam, holidays that abut weekends, and the EST/EDT
  daylight-saving change. Each edge gets a test that pins the *intended* answer.

This is the pure half: every function here takes the holiday calendar as a
``frozenset`` and touches no database. The DB-backed loader and the localtime
aggregate are covered in ``test_localtime_db.py``.

The holiday calendar comes from :data:`tests.conftest.HOLIDAY_DATES`:

    2025-01-01 Wed, 2025-01-20 Mon, 2025-07-04 Fri, 2025-11-27 Thu, 2025-12-25 Thu
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from arxiv.submission import arxiv_localtime as lt

TZ = ZoneInfo("America/New_York")


def biz(year: int, month: int, day: int,
        hour: int = 0, minute: int = 0, second: int = 0) -> datetime:
    """Build a business-tz (America/New_York) aware datetime."""
    return datetime(year, month, day, hour, minute, second, tzinfo=TZ)


# ==========================================================================
# The module must not drag in a database
# ==========================================================================

class TestNoDatabaseImport:
    """The reason this module is split from ``localtime_db``.

    ``arxiv.db``'s package load calls ``configure_db()``, which builds an
    engine from ``CLASSIC_DB_URI``. If that ran merely because something
    asked whether today is a publish day, every caller would need a
    configured database -- and a caller that connects by other means (the
    Cloud SQL Python Connector, with no URI to give) fails outright at
    import.
    """

    def test_importing_does_not_pull_in_arxiv_db(self) -> None:
        """Checked in a subprocess: this pytest session has already imported
        arxiv.db via other test modules, so an in-process assertion would
        pass vacuously no matter what this module does.
        """
        code = ("import sys; import arxiv.submission.arxiv_localtime; "
                "print('arxiv.db' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code],
                             capture_output=True, text=True, check=True)
        assert out.stdout.strip() == "False", (
            "importing arxiv_localtime pulled in arxiv.db -- the DB-free "
            "guarantee is broken; something added a module-scope import"
        )


# ==========================================================================
# Every input must be an aware datetime
# ==========================================================================

# (function, call taking the one datetime under test). Each public function
# that takes a datetime, with each of its datetime parameters.
_DT_FUNCS: list[tuple[str, Callable[[Any, frozenset[str]], Any]]] = [
    ("is_holiday", lambda dt, h: lt.is_holiday(dt, h)),
    ("is_workday", lambda dt, h: lt.is_workday(dt, h)),
    ("is_publish_day", lambda dt, h: lt.is_publish_day(dt, h)),
    ("freeze_policy_time", lambda dt, _h: lt.freeze_policy_time(dt)),
    ("publish_policy_time", lambda dt, _h: lt.publish_policy_time(dt)),
    ("next_freeze_time", lambda dt, h: lt.next_freeze_time(dt, h)),
    ("last_freeze_time", lambda dt, h: lt.last_freeze_time(dt, h)),
    ("next_publish_time", lambda dt, h: lt.next_publish_time(dt, h)),
    ("last_publish_time", lambda dt, h: lt.last_publish_time(dt, h)),
    ("publish_time", lambda dt, h: lt.publish_time(dt, h)),
    ("is_between_freeze_and_publish.now",
     lambda dt, h: lt.is_between_freeze_and_publish(dt, h)),
    ("is_between_freeze_and_publish.last_freeze",
     lambda dt, h: lt.is_between_freeze_and_publish(
         biz(2025, 1, 7, 15), h, last_freeze=dt)),
    ("is_between_freeze_and_publish.next_publish",
     lambda dt, h: lt.is_between_freeze_and_publish(
         biz(2025, 1, 7, 15), h, last_freeze=biz(2025, 1, 7, 14), next_publish=dt)),
    ("pub_mailing_time", lambda dt, h: lt.pub_mailing_time(dt, h)),
    ("pub_date_utc", lambda dt, h: lt.pub_date_utc(dt, h)),
    ("pub_yymmdd", lambda dt, h: lt.pub_yymmdd(dt, h)),
]


class TestRequiresAwareInput:
    """A naive datetime used to be read as the *machine's* local time
    (Eastern on a laptop, UTC on a server), and a bare ``date`` slipped
    through because ``datetime`` subclasses ``date``. Both now raise.
    """

    @pytest.mark.parametrize("call", [c for _, c in _DT_FUNCS], ids=[n for n, _ in _DT_FUNCS])
    def test_naive_datetime_raises(self, call: Callable[..., Any],
                                   holidays: frozenset[str]) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            call(datetime(2025, 1, 7, 15, 0), holidays)

    @pytest.mark.parametrize("call", [c for _, c in _DT_FUNCS], ids=[n for n, _ in _DT_FUNCS])
    def test_bare_date_raises(self, call: Callable[..., Any],
                              holidays: frozenset[str]) -> None:
        with pytest.raises(TypeError, match="timezone-aware datetime"):
            call(date(2025, 1, 7), holidays)

    def test_bare_date_message_suggests_calendar_day(self) -> None:
        with pytest.raises(TypeError, match="calendar day"):
            lt.as_business_tz(date(2025, 1, 7))  # type: ignore[arg-type]

    @pytest.mark.parametrize("value", ["2025-01-07", 1736208000, None])
    def test_other_types_get_generic_message(self, value: Any) -> None:
        with pytest.raises(TypeError, match="timezone-aware datetime") as exc:
            lt.as_business_tz(value)
        assert "calendar day" not in str(exc.value)

    def test_as_business_tz_converts(self) -> None:
        """03:00 UTC on 01-08 is 22:00 EST on 01-07."""
        got = lt.as_business_tz(datetime(2025, 1, 8, 3, 0, tzinfo=UTC))
        assert got == biz(2025, 1, 7, 22, 0)
        assert got.tzinfo is lt.BUSINESS_TZ


class TestBusinessNow:

    def test_utc_evening_is_still_the_business_day(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Tue 23:30 EST is Wed 04:30 UTC: still Tuesday, where
        ``date.today()`` on a UTC server already says Wednesday."""
        class Clock(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime(2025, 1, 8, 4, 30, tzinfo=UTC).astimezone(tz)
        monkeypatch.setattr(lt, "datetime", Clock)
        now = lt.business_now()
        assert now == biz(2025, 1, 7, 23, 30)
        assert now.date() == date(2025, 1, 7)


class TestReturnsAreBusinessTz:
    """Every datetime returned is aware and in BUSINESS_TZ, even for UTC input."""

    @pytest.mark.parametrize("func", [
        lt.next_freeze_time, lt.last_freeze_time, lt.next_publish_time,
        lt.last_publish_time, lt.publish_time, lt.pub_mailing_time,
    ])
    def test_utc_input_gives_business_tz_output(
            self, func: Callable[..., datetime], holidays: frozenset[str]) -> None:
        result = func(datetime(2025, 1, 8, 3, 0, tzinfo=UTC), holidays)
        assert result.tzinfo is lt.BUSINESS_TZ

    @pytest.mark.parametrize("func", [lt.freeze_policy_time, lt.publish_policy_time])
    def test_policy_times_are_business_tz(self, func: Callable[[datetime], datetime]) -> None:
        assert func(datetime(2025, 1, 8, 3, 0, tzinfo=UTC)).tzinfo is lt.BUSINESS_TZ


# ==========================================================================
# Calendar predicates -- is_holiday / is_workday / is_publish_day
# ==========================================================================

class TestPredicatesUseTheBusinessDay:
    """The predicates test the business-tz day of the moment they are given."""

    def test_thanksgiving_evening_in_utc_is_a_holiday(self, holidays: frozenset[str]) -> None:
        """Fri 02:00 UTC is Thu 11-27 21:00 EST, Thanksgiving.

        Passing this datetime to the old ``is_holiday(date)`` returned False:
        ``isoformat()`` of a datetime includes the time, so it never matched.
        """
        assert lt.is_holiday(datetime(2025, 11, 28, 2, 0, tzinfo=UTC), holidays) is True

    def test_utc_date_would_be_the_wrong_day(self, holidays: frozenset[str]) -> None:
        """Tue 01-07 22:00 EST is Wed 01-08 in UTC; it is Tue that counts."""
        moment = biz(2025, 1, 7, 22, 0).astimezone(UTC)
        assert moment.date() == date(2025, 1, 8)
        assert lt.is_publish_day(moment, holidays) is True
        assert lt.is_holiday(datetime(2025, 1, 2, 3, 0, tzinfo=UTC), holidays) is True  # 01-01 22:00 EST


class TestIsHoliday:
    def test_listed_date_is_holiday(self, holidays: frozenset[str]) -> None:
        assert lt.is_holiday(biz(2025, 1, 1), holidays) is True

    def test_ordinary_weekday_is_not_holiday(self, holidays: frozenset[str]) -> None:
        assert lt.is_holiday(biz(2025, 1, 7), holidays) is False

    def test_weekend_is_not_a_holiday(self, holidays: frozenset[str]) -> None:
        """Weekends are handled separately; they are not 'holidays' here."""
        assert lt.is_holiday(biz(2025, 1, 11), holidays) is False  # Saturday


class TestIsWorkday:
    """A workday is a freeze day: a weekday that is not an arXiv holiday."""

    def test_ordinary_weekday_is_workday(self, holidays: frozenset[str]) -> None:
        assert lt.is_workday(biz(2025, 1, 7), holidays) is True  # Tuesday

    def test_saturday_is_not_workday(self, holidays: frozenset[str]) -> None:
        assert lt.is_workday(biz(2025, 1, 11), holidays) is False

    def test_sunday_is_not_workday(self, holidays: frozenset[str]) -> None:
        assert lt.is_workday(biz(2025, 1, 12), holidays) is False

    def test_holiday_weekday_is_not_workday(self, holidays: frozenset[str]) -> None:
        assert lt.is_workday(biz(2025, 1, 1), holidays) is False  # Wed holiday


class TestIsPublishDay:
    """Mailing/announcement runs. Port of ``isPublishDay``.

    - Fri & Sat: cron never runs -> never a publish day.
    - Sun: a publish day only if the *preceding Friday* was a workday.
    - Mon-Thu: a publish day unless the day itself is a holiday.
    """

    def test_weekday_is_publish_day(self, holidays: frozenset[str]) -> None:
        assert lt.is_publish_day(biz(2025, 1, 7), holidays) is True  # Tue

    def test_friday_is_never_publish_day(self, holidays: frozenset[str]) -> None:
        assert lt.is_publish_day(biz(2025, 1, 10), holidays) is False

    def test_saturday_is_never_publish_day(self, holidays: frozenset[str]) -> None:
        assert lt.is_publish_day(biz(2025, 1, 11), holidays) is False

    def test_sunday_publishes_when_prior_friday_was_a_workday(self, holidays: frozenset[str]) -> None:
        """Sun 2025-01-12: the preceding Fri (01-10) was a normal workday."""
        assert lt.is_publish_day(biz(2025, 1, 12), holidays) is True

    def test_sunday_does_not_publish_when_prior_friday_was_a_holiday(self, holidays: frozenset[str]) -> None:
        """Sun 2025-07-06: preceding Fri (07-04) is a holiday -> no publish.

        This is the whole reason Friday holidays are special: the Sunday
        mailing rides on Friday's freeze, so if Friday froze nothing there is
        nothing to mail on Sunday.
        """
        assert lt.is_publish_day(biz(2025, 7, 6), holidays) is False

    def test_holiday_weekday_is_not_publish_day(self, holidays: frozenset[str]) -> None:
        assert lt.is_publish_day(biz(2025, 1, 1), holidays) is False


# ==========================================================================
# Policy times -- freeze_policy_time / publish_policy_time
# ==========================================================================

class TestFreezePolicyTime:
    """Freeze was 16:00 through 2017-01-01, then 14:00 from 2017-01-02 on."""

    def test_before_2017_is_16(self) -> None:
        assert lt.freeze_policy_time(biz(2016, 6, 1)) == biz(2016, 6, 1, 16)

    def test_exactly_2017_01_01_is_still_16(self) -> None:
        """The policy-change boundary: the last 16:00 day is 2017-01-01."""
        assert lt.freeze_policy_time(biz(2017, 1, 1, 23, 59, 59)) == biz(2017, 1, 1, 16)

    def test_2017_01_02_flips_to_14(self) -> None:
        """First 14:00 day is 2017-01-02, from its very first second."""
        assert lt.freeze_policy_time(biz(2017, 1, 2, 0, 0, 0)) == biz(2017, 1, 2, 14)

    def test_modern_dates_are_14(self) -> None:
        assert lt.freeze_policy_time(biz(2025, 1, 7)) == biz(2025, 1, 7, 14)

    def test_boundary_uses_the_business_day_not_the_utc_day(self) -> None:
        """2017-01-02 03:00 UTC is still 2017-01-01 (22:00 EST): a 16:00 day."""
        got = lt.freeze_policy_time(datetime(2017, 1, 2, 3, 0, tzinfo=UTC))
        assert got == biz(2017, 1, 1, 16)

    def test_freeze_is_wall_clock_14_in_summer(self) -> None:
        got = lt.freeze_policy_time(biz(2025, 7, 8, 9))
        assert got == biz(2025, 7, 8, 14)
        assert got.utcoffset() == timedelta(hours=-4)  # EDT


class TestPublishPolicyTime:
    def test_is_20_on_the_business_day(self) -> None:
        assert lt.publish_policy_time(biz(2025, 1, 7, 9)) == biz(2025, 1, 7, 20)

    def test_late_evening_utc_is_the_previous_business_day(self) -> None:
        """01-08 03:00 UTC is 01-07 22:00 EST: that day's 20:00 has passed."""
        got = lt.publish_policy_time(datetime(2025, 1, 8, 3, 0, tzinfo=UTC))
        assert got == biz(2025, 1, 7, 20)


# ==========================================================================
# Workday walking -- _next_workday / _last_workday (private helpers)
# ==========================================================================

class TestWorkdayWalking:
    def test_utc_input_walks_the_business_day(self, holidays: frozenset[str]) -> None:
        """Sat 01-11 03:00 UTC is Fri 01-10 22:00 EST, a workday: unchanged.

        Walking by the UTC date (Saturday) would have moved it to Monday.
        """
        result = lt._next_workday(datetime(2025, 1, 11, 3, 0, tzinfo=UTC), holidays)
        assert result == biz(2025, 1, 10, 22, 0)
        assert result.tzinfo is lt.BUSINESS_TZ

    def test_next_workday_on_a_workday_is_unchanged(self, holidays: frozenset[str]) -> None:
        start = biz(2025, 1, 7, 9, 30)  # Tuesday
        assert lt._next_workday(start, holidays) == start

    def test_friday_is_a_workday(self, holidays: frozenset[str]) -> None:
        """Freeze runs Mon-Fri; Friday is a workday even though it never mails."""
        start = biz(2025, 1, 10, 9, 30)  # Friday
        assert lt._next_workday(start, holidays) == start

    def test_next_workday_preserves_time_of_day(self, holidays: frozenset[str]) -> None:
        """Stepping over a weekend keeps the clock time; only the date moves."""
        # Saturday -> skips Sat/Sun -> Monday, still 09:30.
        result = lt._next_workday(biz(2025, 1, 11, 9, 30), holidays)
        assert result == biz(2025, 1, 13, 9, 30)

    def test_next_workday_skips_weekend_and_monday_holiday(self, holidays: frozenset[str]) -> None:
        """Sat -> Sun -> Mon(MLK holiday) -> Tue 2025-01-21."""
        result = lt._next_workday(biz(2025, 1, 18, 8, 0), holidays)
        assert result == biz(2025, 1, 21, 8, 0)

    def test_last_workday_steps_back_over_weekend(self, holidays: frozenset[str]) -> None:
        """Sunday steps back to Friday, preserving time."""
        result = lt._last_workday(biz(2025, 1, 12, 9, 30), holidays)
        assert result == biz(2025, 1, 10, 9, 30)

    def test_last_workday_skips_back_over_holiday(self, holidays: frozenset[str]) -> None:
        """Mon 2025-01-20 is MLK holiday -> step back to Fri 2025-01-17."""
        result = lt._last_workday(biz(2025, 1, 20, 9, 30), holidays)
        assert result == biz(2025, 1, 17, 9, 30)


# ==========================================================================
# next_freeze_time -- the submission deadline
# ==========================================================================

class TestNextFreezeTime:
    """Next freeze at/after a submission time. Freeze hour is 14:00.

    The critical boundary is the freeze second itself: submitting *at* 14:00
    means the deadline has passed, so the next freeze is the next workday.
    """

    def test_before_freeze_hour_freezes_today(self, holidays: frozenset[str]) -> None:
        result = lt.next_freeze_time(biz(2025, 1, 7, 9, 0), holidays)
        assert result == biz(2025, 1, 7, 14, 0)

    def test_one_second_before_freeze_still_freezes_today(self, holidays: frozenset[str]) -> None:
        """13:59:59 -> today's 14:00. The deadline has not yet passed."""
        result = lt.next_freeze_time(biz(2025, 1, 7, 13, 59, 59), holidays)
        assert result == biz(2025, 1, 7, 14, 0)

    def test_exactly_at_freeze_hour_rolls_to_next_workday(self, holidays: frozenset[str]) -> None:
        """14:00:00 exactly -> the deadline passed -> tomorrow's freeze.

        This is the key deadline semantic: hitting 14:00 on the dot misses
        today's freeze.
        """
        result = lt.next_freeze_time(biz(2025, 1, 7, 14, 0, 0), holidays)
        assert result == biz(2025, 1, 8, 14, 0)

    def test_friday_after_freeze_rolls_to_monday(self, holidays: frozenset[str]) -> None:
        """Fri 15:00 -> Sat/Sun skipped -> Mon 2025-01-13 14:00."""
        result = lt.next_freeze_time(biz(2025, 1, 10, 15, 0), holidays)
        assert result == biz(2025, 1, 13, 14, 0)

    def test_friday_before_freeze_freezes_friday(self, holidays: frozenset[str]) -> None:
        result = lt.next_freeze_time(biz(2025, 1, 10, 13, 0), holidays)
        assert result == biz(2025, 1, 10, 14, 0)

    def test_rolls_over_weekend_into_monday_holiday(self, holidays: frozenset[str]) -> None:
        """Fri 2025-01-17 15:00 -> Sat/Sun/Mon(MLK) skipped -> Tue 01-21 14:00."""
        result = lt.next_freeze_time(biz(2025, 1, 17, 15, 0), holidays)
        assert result == biz(2025, 1, 21, 14, 0)

    def test_utc_input_is_converted_to_business_tz(self, holidays: frozenset[str]) -> None:
        """Aware input in any zone is converted to business tz first."""
        aware_utc = datetime(2025, 1, 7, 14, 0, tzinfo=ZoneInfo("UTC"))
        # 14:00 UTC == 09:00 EST -> still before the 14:00 EST freeze.
        result = lt.next_freeze_time(aware_utc, holidays)
        assert result == biz(2025, 1, 7, 14, 0)


# ==========================================================================
# last_freeze_time -- most recent freeze at/before a moment
# ==========================================================================

class TestLastFreezeTime:
    def test_before_freeze_hour_uses_previous_workday(self, holidays: frozenset[str]) -> None:
        """13:00 Tue -> last freeze was Mon 2025-01-06 14:00."""
        result = lt.last_freeze_time(biz(2025, 1, 7, 13, 0), holidays)
        assert result == biz(2025, 1, 6, 14, 0)

    def test_exactly_at_freeze_hour_returns_today(self, holidays: frozenset[str]) -> None:
        """At 14:00 exactly, the freeze *is* today's -- not yesterday's.

        :func:`is_between_freeze_and_publish` relies on this inclusive edge.
        """
        result = lt.last_freeze_time(biz(2025, 1, 7, 14, 0), holidays)
        assert result == biz(2025, 1, 7, 14, 0)

    def test_after_freeze_hour_returns_today(self, holidays: frozenset[str]) -> None:
        result = lt.last_freeze_time(biz(2025, 1, 7, 15, 0), holidays)
        assert result == biz(2025, 1, 7, 14, 0)

    def test_monday_before_freeze_steps_back_over_weekend(self, holidays: frozenset[str]) -> None:
        """Mon 2025-01-13 09:00 -> last freeze Fri 2025-01-10 14:00."""
        result = lt.last_freeze_time(biz(2025, 1, 13, 9, 0), holidays)
        assert result == biz(2025, 1, 10, 14, 0)


# ==========================================================================
# next_publish_time -- the next scheduled mailing
# ==========================================================================

class TestNextPublishTime:
    """Next mailing from a moment. Publish hour is 20:00.

    Like the freeze edge, hitting 20:00 exactly means today's mailing has
    gone -> roll to the next publish day.
    """

    def test_before_publish_hour_publishes_today(self, holidays: frozenset[str]) -> None:
        result = lt.next_publish_time(biz(2025, 1, 7, 19, 0), holidays)
        assert result == biz(2025, 1, 7, 20, 0)

    def test_exactly_at_publish_hour_rolls_forward(self, holidays: frozenset[str]) -> None:
        """20:00:00 -> today's mailing already ran -> next publish day."""
        result = lt.next_publish_time(biz(2025, 1, 7, 20, 0), holidays)
        assert result == biz(2025, 1, 8, 20, 0)

    def test_friday_evening_skips_to_sunday(self, holidays: frozenset[str]) -> None:
        """Fri after publish: Sat never publishes, Sun does (Fri was a workday).

        Fri 2025-01-10 21:00 -> Sat skipped -> Sun 2025-01-12 20:00.
        """
        result = lt.next_publish_time(biz(2025, 1, 10, 21, 0), holidays)
        assert result == biz(2025, 1, 12, 20, 0)

    def test_friday_holiday_skips_sunday_to_monday(self, holidays: frozenset[str]) -> None:
        """With Fri 07-04 a holiday, Sun 07-06 does not publish -> Mon 07-07.

        Thu 2025-07-03 21:00 -> Fri(holiday)/Sat/Sun all skipped -> Mon 20:00.
        """
        result = lt.next_publish_time(biz(2025, 7, 3, 21, 0), holidays)
        assert result == biz(2025, 7, 7, 20, 0)


# ==========================================================================
# last_publish_time -- the mailing that should most recently have run
# ==========================================================================

class TestLastPublishTime:
    """Backward counterpart of ``next_publish_time``.

    Answers "when was the mailing that should already have gone out", which
    is what a monitor needs to notice a publish run that never started.
    """

    def test_exactly_at_publish_hour_is_today(self, holidays: frozenset[str]) -> None:
        """20:00:00 on a publish day -> today's mailing, not yesterday's."""
        result = lt.last_publish_time(biz(2025, 1, 7, 20, 0), holidays)
        assert result == biz(2025, 1, 7, 20, 0)

    def test_before_publish_hour_walks_back(self, holidays: frozenset[str]) -> None:
        """Tue 19:00 -> tonight's mailing has not run yet -> Mon 20:00."""
        result = lt.last_publish_time(biz(2025, 1, 7, 19, 0), holidays)
        assert result == biz(2025, 1, 6, 20, 0)

    def test_saturday_walks_back_past_friday(self, holidays: frozenset[str]) -> None:
        """Neither Sat nor Fri publishes -> Thu 2025-01-09 20:00."""
        result = lt.last_publish_time(biz(2025, 1, 11, 12, 0), holidays)
        assert result == biz(2025, 1, 9, 20, 0)

    def test_sunday_evening_is_sunday(self, holidays: frozenset[str]) -> None:
        """Sun does publish when the preceding Fri was a workday."""
        result = lt.last_publish_time(biz(2025, 1, 12, 21, 0), holidays)
        assert result == biz(2025, 1, 12, 20, 0)

    def test_walks_back_over_a_holiday(self, holidays: frozenset[str]) -> None:
        """Mon 01-20 is a holiday -> the last mailing was Sun 01-19."""
        result = lt.last_publish_time(biz(2025, 1, 20, 21, 0), holidays)
        assert result == biz(2025, 1, 19, 20, 0)

    def test_friday_holiday_also_kills_the_sunday(self, holidays: frozenset[str]) -> None:
        """Fri 07-04 holiday -> Sun 07-06 does not publish either -> Thu 07-03."""
        result = lt.last_publish_time(biz(2025, 7, 7, 10, 0), holidays)
        assert result == biz(2025, 7, 3, 20, 0)


# ==========================================================================
# publish_time -- when a paper submitted at ``now`` gets announced
# ==========================================================================

class TestPublishTime:
    """End-to-end: submission time -> its freeze -> the mailing after it."""

    def test_morning_submission_publishes_same_evening(self, holidays: frozenset[str]) -> None:
        """Submit Tue 09:00 -> freeze Tue 14:00 -> mail Tue 20:00."""
        result = lt.publish_time(biz(2025, 1, 7, 9, 0), holidays)
        assert result == biz(2025, 1, 7, 20, 0)

    def test_submission_after_freeze_publishes_next_day(self, holidays: frozenset[str]) -> None:
        """Submit Tue 15:00 (deadline missed) -> freeze Wed 14:00 -> Wed 20:00."""
        result = lt.publish_time(biz(2025, 1, 7, 15, 0), holidays)
        assert result == biz(2025, 1, 8, 20, 0)

    def test_submission_before_friday_holiday_weekend(self, holidays: frozenset[str]) -> None:
        """Thu 07-03 after freeze -> next freeze Mon 07-07 -> mail Mon 20:00.

        Fri 07-04 holiday plus the weekend push both freeze and mailing to
        Monday.
        """
        result = lt.publish_time(biz(2025, 7, 3, 15, 0), holidays)
        assert result == biz(2025, 7, 7, 20, 0)


# ==========================================================================
# is_between_freeze_and_publish
# ==========================================================================

class TestIsBetweenFreezeAndPublish:
    """True while ``now`` sits in the freeze->publish window (14:00..20:00).

    The window is inclusive at the freeze edge and carries a one-minute
    cushion past publish to avoid races.
    """

    def test_just_before_freeze_is_false(self, holidays: frozenset[str]) -> None:
        assert lt.is_between_freeze_and_publish(
            biz(2025, 1, 7, 13, 0), holidays) is False

    def test_exactly_at_freeze_is_true(self, holidays: frozenset[str]) -> None:
        """14:00 exactly is inside the window (inclusive lower edge)."""
        assert lt.is_between_freeze_and_publish(
            biz(2025, 1, 7, 14, 0), holidays) is True

    def test_mid_window_is_true(self, holidays: frozenset[str]) -> None:
        assert lt.is_between_freeze_and_publish(
            biz(2025, 1, 7, 15, 0), holidays) is True

    def test_at_publish_is_true(self, holidays: frozenset[str]) -> None:
        assert lt.is_between_freeze_and_publish(
            biz(2025, 1, 7, 20, 0), holidays) is True

    def test_within_one_minute_cushion_is_true(self, holidays: frozenset[str]) -> None:
        """20:01 -> still true; the cushion guards the publish edge."""
        assert lt.is_between_freeze_and_publish(
            biz(2025, 1, 7, 20, 1), holidays) is True

    def test_past_cushion_is_false(self, holidays: frozenset[str]) -> None:
        """20:02 -> past the one-minute cushion -> outside the window."""
        assert lt.is_between_freeze_and_publish(
            biz(2025, 1, 7, 20, 2), holidays) is False

    def test_utc_now_compares_as_the_same_instant(self, holidays: frozenset[str]) -> None:
        """Tue 15:00 EST given as 20:00 UTC is still inside the window."""
        now = datetime(2025, 1, 7, 20, 0, tzinfo=UTC)
        assert lt.is_between_freeze_and_publish(now, holidays) is True


# ==========================================================================
# pub_yymmdd -- mail_id stamp for the freeze cycle in flight
# ==========================================================================

class TestPubYymmdd:
    """The mailing that the most recently passed freeze lands in.

    The stamp is the UTC date of that mailing (perl ``pub_yymmdd`` sets UTC
    before ``strftime``), so a 20:00 business-tz mailing carries the date of
    the next day.
    """

    def test_same_day_after_publish(self, holidays: frozenset[str]) -> None:
        """Wed 21:00: Wed's freeze, Wed 20:00 EST mailing = Thu 01:00 UTC."""
        assert lt.pub_yymmdd(biz(2025, 1, 8, 21, 0), holidays) == "250109"

    def test_before_freeze_uses_the_previous_cycle(self, holidays: frozenset[str]) -> None:
        """Thu 10:00 is before Thu's freeze -> still Wed's cycle."""
        assert lt.pub_yymmdd(biz(2025, 1, 9, 10, 0), holidays) == "250109"

    def test_friday_freeze_announces_on_sunday(self, holidays: frozenset[str]) -> None:
        """This is why it is not ``last_publish_time``: that would say Thu 01-09.

        The Sunday 20:00 mailing is stamped with Monday's UTC date.
        """
        assert lt.pub_yymmdd(biz(2025, 1, 10, 15, 0), holidays) == "250113"
        assert lt.last_publish_time(biz(2025, 1, 10, 15, 0), holidays) == biz(2025, 1, 9, 20, 0)

    def test_holiday_has_no_freeze_of_its_own(self, holidays: frozenset[str]) -> None:
        """Thu 11-27 is a holiday: no freeze ran, so the cycle is Wed 11-26's."""
        assert lt.pub_yymmdd(biz(2025, 11, 27, 15, 0), holidays) == "251127"

    def test_summer_mailing_is_midnight_utc(self, holidays: frozenset[str]) -> None:
        """EDT: Tue 20:00 = Wed 00:00 UTC, still the next day's date."""
        assert lt.pub_yymmdd(biz(2025, 7, 8, 21, 0), holidays) == "250709"


class TestPubMailingTimeAndDate:
    """``pub_yymmdd`` is built from an aware mailing time and its UTC date."""

    def test_mailing_time_is_the_business_tz_moment(self, holidays: frozenset[str]) -> None:
        """Fri 15:00 (after Fri's freeze) -> Sun 20:00 EST mailing."""
        got = lt.pub_mailing_time(biz(2025, 1, 10, 15, 0), holidays)
        assert got == biz(2025, 1, 12, 20, 0)
        assert got.tzinfo is lt.BUSINESS_TZ

    def test_date_utc_is_the_mailing_s_utc_date(self, holidays: frozenset[str]) -> None:
        """Sun 20:00 EST = Mon 01:00 UTC -> Monday."""
        assert lt.pub_date_utc(biz(2025, 1, 10, 15, 0), holidays) == date(2025, 1, 13)

    def test_yymmdd_formats_the_utc_date(self, holidays: frozenset[str]) -> None:
        dt = biz(2025, 1, 10, 15, 0)
        assert lt.pub_yymmdd(dt, holidays) == lt.pub_date_utc(dt, holidays).strftime("%y%m%d")


# ==========================================================================
# Daylight-saving boundary -- the EST <-> EDT change
# ==========================================================================

class TestDaylightSavingBoundary:
    """Behaviour across the actual DST transitions, not just Jan vs July.

    2025 US transitions (America/New_York):
      * spring forward: Sun 2025-03-09, 02:00 EST -> 03:00 EDT (an hour vanishes)
      * fall back:      Sun 2025-11-02, 02:00 EDT -> 01:00 EST (an hour repeats)

    Two things matter here:

    * the reported ``arxiv_tz`` label flips exactly at the transition; and
    * ``duration_to_freeze`` is a *wall-clock* difference. ``next_freeze`` and
      ``now`` share one ``ZoneInfo`` object, and Python subtracts same-tzinfo
      datetimes on their naive wall values -- offsets ignored. So the freeze is
      always pinned to 14:00 wall-clock and the countdown counts wall hours,
      which across a DST change is NOT the real elapsed time. These tests pin
      that intended wall-clock semantics.
    """

    def test_freeze_pinned_to_wall_clock_1400_after_spring_forward(
            self, holidays: frozenset[str]) -> None:
        """A freeze on an EDT day is 14:00 EDT, regardless of the EST start.

        Submit Fri 2025-03-07 15:00 EST (after freeze) -> next freeze is Mon
        2025-03-10 14:00 *EDT*: the freeze tracks 14:00 local wall time, so it
        lands an hour earlier in real (UTC) terms than the naive EST reading.
        """
        result = lt.next_freeze_time(biz(2025, 3, 7, 15, 0), holidays)
        assert result == biz(2025, 3, 10, 14, 0)
        assert result.utcoffset() == timedelta(hours=-4)  # EDT
