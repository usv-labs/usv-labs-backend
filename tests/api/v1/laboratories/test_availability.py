import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.api.v1.laboratories.availability import Booking, build_slots
from app.core.enums import ReservationStatus, SlotState

TZ = ZoneInfo("Europe/Bucharest")
DAY = date(2026, 11, 23)  # a Monday, no DST change
OPEN, CLOSE = time(8, 0), time(22, 0)


def at(hhmm: str, day: date = DAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), TZ)


def booking(start: str, end: str, status: ReservationStatus) -> Booking:
    return Booking(uuid.uuid4(), at(start), at(end), status)


def one_day(*bookings: Booking):
    return build_slots(DAY, DAY, OPEN, CLOSE, TZ, bookings)


def by_start(slots):
    return {s.start_at.strftime("%H:%M"): s for s in slots}


def test_slots_cover_opening_hours_in_half_hours():
    slots = one_day()

    assert len(slots) == 28  # 14 hours x 2
    assert slots[0].start_at == at("08:00")
    assert slots[-1].end_at == at("22:00")
    assert all(s.end_at - s.start_at == timedelta(minutes=30) for s in slots)
    assert all(s.state == SlotState.FREE for s in slots)


def test_approved_booking_occupies_only_its_slots():
    lab_class = booking("10:00", "12:00", ReservationStatus.APPROVED)
    slots = by_start(one_day(lab_class))

    for hhmm in ("10:00", "10:30", "11:00", "11:30"):
        assert slots[hhmm].state == SlotState.OCCUPIED
        assert slots[hhmm].reservation_id == lab_class.id
    # touching edges are not overlaps
    assert slots["09:30"].state == SlotState.FREE
    assert slots["12:00"].state == SlotState.FREE


def test_booking_at_opening_and_closing_edges():
    first = booking("08:00", "08:30", ReservationStatus.APPROVED)
    last = booking("21:30", "22:00", ReservationStatus.APPROVED)
    slots = one_day(first, last)

    assert slots[0].state == SlotState.OCCUPIED
    assert slots[-1].state == SlotState.OCCUPIED
    assert all(s.state == SlotState.FREE for s in slots[1:-1])


def test_pending_request_marks_slot_pending_without_id():
    slots = by_start(one_day(booking("14:00", "15:00", ReservationStatus.PENDING)))

    assert slots["14:00"].state == SlotState.PENDING
    assert slots["14:30"].state == SlotState.PENDING
    assert slots["14:00"].reservation_id is None
    assert slots["15:00"].state == SlotState.FREE


def test_approved_wins_over_pending_on_same_slot():
    approved = booking("14:00", "15:00", ReservationStatus.APPROVED)
    pending = booking("14:30", "15:30", ReservationStatus.PENDING)
    slots = by_start(one_day(approved, pending))

    assert slots["14:30"].state == SlotState.OCCUPIED
    assert slots["14:30"].reservation_id == approved.id
    assert slots["15:00"].state == SlotState.PENDING


def test_finished_or_dropped_bookings_follow_their_status():
    slots = by_start(
        one_day(
            booking("09:00", "10:00", ReservationStatus.COMPLETED),
            booking("10:00", "11:00", ReservationStatus.REJECTED),
            booking("11:00", "12:00", ReservationStatus.CANCELLED),
            booking("12:00", "13:00", ReservationStatus.EXPIRED),
        )
    )

    assert slots["09:00"].state == SlotState.OCCUPIED  # the lab was used
    for hhmm in ("10:00", "11:00", "12:00"):
        assert slots[hhmm].state == SlotState.FREE


def test_multi_day_range_repeats_daily_hours():
    slots = build_slots(DAY, DAY + timedelta(days=6), OPEN, CLOSE, TZ, [])

    assert len(slots) == 7 * 28
    assert slots[28].start_at == at("08:00", DAY + timedelta(days=1))


def test_offsets_follow_daylight_saving_change():
    # Romania leaves summer time on Sunday 25 Oct 2026 at 04:00 (+03:00 -> +02:00)
    sat, sun = date(2026, 10, 24), date(2026, 10, 25)
    slots = build_slots(sat, sun, OPEN, CLOSE, TZ, [])

    assert slots[0].start_at.utcoffset() == timedelta(hours=3)
    assert slots[28].start_at.utcoffset() == timedelta(hours=2)
    assert slots[28].start_at.hour == 8  # still opens at 08:00 local time
