"""Date/time calculations for the arXiv ``localtime``

Business logic of arXiv business days/hours

The submission workflow answered by these values is: "If I submitted a
paper now, when does it freeze, when is it announced, and when is the
announcement after that (if I miss the deadline)?"

Pure date arithmetic: every function here takes the holiday calendar as a
``frozenset`` of ISO8601 date strings and touches no database, so importing
this module never pulls in ``arxiv.db`` (whose package load builds an engine
from ``CLASSIC_DB_URI``). Loading the calendar, and the aggregate the
localtime page renders, live in :mod:`arxiv.submission.localtime_db`.

Timezones
---------
Every public function takes a timezone-aware :class:`~datetime.datetime`
and raises on anything else:

* a naive datetime raises :class:`ValueError`. ``astimezone`` would read it
  as the machine's local time, which is Eastern on a laptop and UTC on a
  server, so the same call gave different answers in different places;
* a bare :class:`~datetime.date` raises :class:`TypeError`. A date has no
  timezone, so it cannot say *which* calendar day it is. Pass a moment and
  the function works out its day in :data:`BUSINESS_TZ`; for a known
  business-tz day use ``datetime(y, m, d, tzinfo=BUSINESS_TZ)``.

The input may be in any zone; it is converted to :data:`BUSINESS_TZ` first.
That conversion also keeps the day arithmetic right: adding
``timedelta(days=1)`` to a ``BUSINESS_TZ`` datetime moves the wall clock, so
a 14:00 freeze stays 14:00 across a DST change.

Every datetime returned is aware and in :data:`BUSINESS_TZ`. The two values
that cannot carry a timezone say which one they mean in their name:
:func:`pub_date_utc` (a ``date``) and :func:`pub_yymmdd` (its ``YYMMDD``
string) are both UTC calendar dates.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

# Timezone of the arXiv business offices (freeze / publish policy is
# expressed in this zone). Port of $ARXIV_OFFICES_BUSINESS_TZ from
# arXiv::Config::MainSite.
BUSINESS_TZ = ZoneInfo("America/New_York")

# Hour of day (in BUSINESS_TZ) at which the daily publish/mailing runs.
# Port of arXiv::Submit::Util::publish_hour_policy (constant 20:00).
PUBLISH_HOUR = 20

# Last day of the 16:00 freeze; 14:00 from the day after.
_LAST_16H_FREEZE_DAY = date(2017, 1, 1)


# --------------------------------------------------------------------------
# Timezone guard
# --------------------------------------------------------------------------

def as_business_tz(dt: datetime, name: str = "dt") -> datetime:
    """Return ``dt`` in BUSINESS_TZ; refuse anything but an aware datetime.

    Every public function here runs its datetime arguments through this.
    Callers can use it too, to get a moment's business-tz day:
    ``as_business_tz(now).date()``. ``name`` is the caller's parameter
    name, for the error message.

    The ``isinstance`` checks look unreachable to a type checker; they
    are there for callers that pass a ``date`` or something else anyway.
    """
    if not isinstance(dt, datetime):
        got = f"{name} must be a timezone-aware datetime, got {type(dt).__name__} {dt!r}."
        if isinstance(dt, date):
            raise TypeError(f"{got} For a business-tz calendar day use"
                            f" datetime(y, m, d, tzinfo=BUSINESS_TZ).")
        raise TypeError(got)
    if dt.utcoffset() is None:
        raise ValueError(
            f"{name} must be timezone-aware, got naive {dt.isoformat()}")
    return dt.astimezone(BUSINESS_TZ)


def business_now() -> datetime:
    """The current moment, in BUSINESS_TZ.

    Its ``.date()`` is today's business-tz day. Not ``date.today()``: that
    is the machine's local date, which on a UTC server is already tomorrow
    from 19:00/20:00 Eastern on.
    """
    return datetime.now(BUSINESS_TZ)


def _at(t0: date, hour: int) -> datetime:
    """``hour``:00 in BUSINESS_TZ on business-tz calendar date ``t0``."""
    return datetime(t0.year, t0.month, t0.day, hour, tzinfo=BUSINESS_TZ)


# --------------------------------------------------------------------------
# Calendar predicates
# --------------------------------------------------------------------------
# The public predicates take a moment and test its business-tz day. The
# ``_..._date`` versions take that day as a ``date`` and are only for use
# inside this module, on dates already taken in BUSINESS_TZ.

def _is_holiday_date(t0: date, holidays: frozenset[str]) -> bool:
    return t0.isoformat() in holidays


def _is_workday_date(t0: date, holidays: frozenset[str]) -> bool:
    # Python ``date.weekday()``: Mon=0 .. Sun=6, so 5/6 are Sat/Sun.
    return not _is_holiday_date(t0, holidays) and t0.weekday() < 5


def _is_publish_date(t0: date, holidays: frozenset[str]) -> bool:
    wd = t0.weekday()  # Mon=0 .. Sun=6
    if wd in (4, 5):          # Friday, Saturday
        return False
    if wd == 6:               # Sunday
        friday = t0 - timedelta(days=2)
        return not _is_holiday_date(friday, holidays)
    return not _is_holiday_date(t0, holidays)  # Monday..Thursday


def is_holiday(dt: datetime, holidays: frozenset[str]) -> bool:
    """True if ``dt``'s business-tz day is an arXiv holiday.

    Port of ``is_holiday_iso8601``. Weekends are *not* holidays here.
    ``holidays`` is the ISO8601 date set from :func:`get_holidays`.
    """
    return _is_holiday_date(as_business_tz(dt).date(), holidays)


def is_workday(dt: datetime, holidays: frozenset[str]) -> bool:
    """True if there is a freeze on ``dt``'s business-tz day: not a holiday
    and not a weekend.
    """
    return _is_workday_date(as_business_tz(dt).date(), holidays)


def is_publish_day(dt: datetime, holidays: frozenset[str]) -> bool:
    """True if ``dt``'s business-tz day is a publish/mailing day.
    Port of ``isPublishDay``.

    - Fri/Sat: never a publish day (cron does not run).
    - Sun: a publish day only if the preceding Friday was not a holiday.
    - Mon-Thu: a publish day unless it is a holiday.
    """
    return _is_publish_date(as_business_tz(dt).date(), holidays)


# --------------------------------------------------------------------------
# Policy times
# --------------------------------------------------------------------------

def _freeze_hour(t0: date) -> int:
    """Freeze hour (in BUSINESS_TZ) on business-tz date ``t0``.

    Port of ``freeze_hour_policy``. Freeze was 16:00 through 2017-01-01
    and 14:00 from 2017-01-02 onward. Comparing a ``datetime`` with a
    ``date`` raises, so a datetime passed here by mistake fails loudly.
    """
    return 16 if t0 <= _LAST_16H_FREEZE_DAY else 14


def freeze_policy_time(dt: datetime) -> datetime:
    """The freeze moment on ``dt``'s business-tz day, whether or not a
    freeze runs that day (holidays and weekends are not checked).

    Replaces ``freeze_hour_policy``, which returned a bare hour; the hour
    is ``freeze_policy_time(dt).hour``, in BUSINESS_TZ.
    """
    t0 = as_business_tz(dt).date()
    return _at(t0, _freeze_hour(t0))


def publish_policy_time(dt: datetime) -> datetime:
    """The publish moment (20:00) on ``dt``'s business-tz day, whether or
    not a mailing runs that day.

    Replaces ``publish_hour_policy``, which returned a bare hour.
    """
    return _at(as_business_tz(dt).date(), PUBLISH_HOUR)


# --------------------------------------------------------------------------
# Workday walking
# --------------------------------------------------------------------------

def _next_workday(dt: datetime, holidays: frozenset[str]) -> datetime:
    """Advance to the next workday, keeping the business-tz time of day.

    Port of ``next_workday``: steps forward over holidays and weekends.
    """
    dt = as_business_tz(dt)
    t0 = dt.date()
    while not _is_workday_date(t0, holidays):
        t0 += timedelta(days=1)
    return dt.replace(year=t0.year, month=t0.month, day=t0.day)


def _last_workday(dt: datetime, holidays: frozenset[str]) -> datetime:
    """Step back to the previous workday, keeping the business-tz time of day.

    Port of ``last_workday``: steps backward over holidays and weekends.
    """
    dt = as_business_tz(dt)
    t0 = dt.date()
    while not _is_workday_date(t0, holidays):
        t0 -= timedelta(days=1)
    return dt.replace(year=t0.year, month=t0.month, day=t0.day)


# --------------------------------------------------------------------------
# Freeze times
# --------------------------------------------------------------------------

def next_freeze_time(submit_dt: datetime, holidays: frozenset[str]) -> datetime:
    """Next freeze at/after ``submit_dt``. Port of ``next_freeze_time``.

    Freezes happen only on workdays (holidays and weekends are skipped).
    """
    submit_dt = as_business_tz(submit_dt, "submit_dt")

    # Start with the start of the submission day (business tz).
    freeze = _at(submit_dt.date(), 0)

    # Move to the next day if today's freeze has already passed.
    if submit_dt.hour >= _freeze_hour(freeze.date()):
        freeze += timedelta(days=1)

    # Move past holidays / weekends.
    freeze = _next_workday(freeze, holidays)

    # Set the freeze hour for the (possibly different) freeze day.
    return freeze.replace(hour=_freeze_hour(freeze.date()))


def last_freeze_time(dt: datetime, holidays: frozenset[str]) -> datetime:
    """Most recent freeze at/before ``dt``. Port of ``last_freeze_time``.

    If ``dt`` is exactly the freeze time it returns ``dt`` (the freeze on
    that day), not the previous one -- relied upon by
    :func:`is_between_freeze_and_publish`.
    """
    dt = as_business_tz(dt)
    freeze = _at(dt.date(), 0)
    if dt.hour < _freeze_hour(dt.date()):
        freeze -= timedelta(days=1)
    freeze = _last_workday(freeze, holidays)
    return freeze.replace(hour=_freeze_hour(freeze.date()))


# --------------------------------------------------------------------------
# Publish / mail times
# --------------------------------------------------------------------------

def next_publish_time(dt: datetime, holidays: frozenset[str]) -> datetime:
    """Next upcoming publish time from ``dt``. Port of ``next_publish_time``.

    NOTE: this is *not* the publish time for a submission made at ``dt``;
    it is the next scheduled mailing. For a submission's publish time use
    :func:`publish_time`.
    """
    dt = as_business_tz(dt)
    publish = _at(dt.date(), 12)

    # Move to the next day if the publish hour has already passed.
    if dt.hour >= PUBLISH_HOUR:
        publish += timedelta(days=1)

    while not _is_publish_date(publish.date(), holidays):
        publish += timedelta(days=1)

    return publish.replace(hour=PUBLISH_HOUR)


def last_publish_time(dt: datetime, holidays: frozenset[str]) -> datetime:
    """Most recent publish time at/before ``dt``.

    The backward-walking counterpart to :func:`next_publish_time`, answering
    "when was the mailing that should have run most recently" rather than
    "when is the next one". Used to detect a publish run that never started.

    Boundary: at/after today's 20:00 on a publish day returns today's publish
    time; strictly before it walks back to the most recent prior publish day.
    """
    dt = as_business_tz(dt)
    publish = _at(dt.date(), 0)
    if dt.hour < PUBLISH_HOUR:
        publish -= timedelta(days=1)

    while not _is_publish_date(publish.date(), holidays):
        publish -= timedelta(days=1)

    return publish.replace(hour=PUBLISH_HOUR)


def publish_time(submit_dt: datetime, holidays: frozenset[str]) -> datetime:
    """Publish time for a paper submitted at ``submit_dt``. Port of ``publish_time``.

    Take the submission time, find the next freeze after it, then the next
    publish after that freeze.
    """
    submit_dt = as_business_tz(submit_dt, "submit_dt")
    return next_publish_time(next_freeze_time(submit_dt, holidays), holidays)


def is_between_freeze_and_publish(
    now: datetime,
    holidays: frozenset[str],
    last_freeze: datetime | None = None,
    next_publish: datetime | None = None,
) -> bool:
    """True if ``now`` falls between the last freeze and the following publish.

    Port of ``is_between_freeze_and_publish``. A one-minute cushion is added
    to the publish edge to avoid races. ``last_freeze`` and ``next_publish``,
    when given, must be aware too.
    """
    now = as_business_tz(now, "now")
    if last_freeze is None:
        last_freeze = last_freeze_time(now, holidays)
    else:
        last_freeze = as_business_tz(last_freeze, "last_freeze")
    if next_publish is None:
        next_publish = next_publish_time(last_freeze, holidays)
    else:
        next_publish = as_business_tz(next_publish, "next_publish")
    next_publish = next_publish + timedelta(minutes=1)
    return last_freeze <= now <= next_publish


# --------------------------------------------------------------------------
# The mailing a freeze cycle lands in (mail_id)
# --------------------------------------------------------------------------

def pub_mailing_time(dt: datetime, holidays: frozenset[str]) -> datetime:
    """The mailing for the freeze most recently passed at ``dt``.

    This is the mailing a paper frozen in the current cycle lands in, so it
    is *not* :func:`last_publish_time`: a Friday freeze announces on the
    following Sunday, two days after a mailing that already ran on Thursday.

    Aware, in BUSINESS_TZ (e.g. Mon 20:00 EST). :func:`pub_date_utc` and
    :func:`pub_yymmdd` are its UTC calendar date.
    """
    return next_publish_time(last_freeze_time(dt, holidays), holidays)


def pub_date_utc(dt: datetime, holidays: frozenset[str]) -> date:
    """UTC calendar date of :func:`pub_mailing_time`.

    This is the date ``arXiv_next_mail.mail_id`` and ``arXiv_updates.date``
    carry. The perl takes it in UTC (``set_time_zone('UTC')`` before
    ``strftime``), and the 20:00 business-tz mailing is already the next
    UTC day, so a Monday-evening mailing is dated Tuesday -- the date of
    the public listing.
    """
    return pub_mailing_time(dt, holidays).astimezone(UTC).date()


def pub_yymmdd(dt: datetime, holidays: frozenset[str]) -> str:
    """:func:`pub_date_utc` as ``YYMMDD``. Port of ``pub_yymmdd``.

    The stamp written to ``arXiv_next_mail.mail_id``. It is a UTC date.
    """
    return pub_date_utc(dt, holidays).strftime("%y%m%d")
