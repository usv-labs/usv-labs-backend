from sqlalchemy.exc import DBAPIError, IntegrityError

from app.api.v1.reservations.service import is_booking_conflict


def db_error(cls: type[DBAPIError], sqlstate: str, constraint: str | None = None):
    """A SQLAlchemy error shaped like the asyncpg one (SQLSTATE + cause)."""
    cause = Exception()
    cause.sqlstate, cause.constraint_name = sqlstate, constraint
    orig = Exception()
    orig.sqlstate, orig.__cause__ = sqlstate, cause
    return cls("INSERT INTO reservations ...", {}, orig)


def test_overlap_constraint_is_a_conflict():
    exc = db_error(IntegrityError, "23P01", "reservations_no_overlap")

    assert is_booking_conflict(exc)


def test_deadlock_between_concurrent_bookings_is_a_conflict():
    assert is_booking_conflict(db_error(DBAPIError, "40P01"))


def test_other_database_errors_are_not_conflicts():
    for exc in (
        db_error(IntegrityError, "23503", "fk_reservations_user_id_users"),
        db_error(IntegrityError, "23P01", "some_other_exclusion"),
        db_error(DBAPIError, "57014"),  # query cancelled
    ):
        assert not is_booking_conflict(exc)
