"""Reading a constraint violation the way the database reported it."""

from sqlalchemy.exc import IntegrityError


def driver_message(error: IntegrityError) -> str:
    """The database's own message, without the statement SQLAlchemy appends.

    This distinction is the whole of the matching below. ``str(error)`` includes
    the failing ``INSERT``, whose column list names **both** anchors, so any
    match against it reports whichever the loop tests first — a bug that passes
    every test built on a hand-written error and fails against a real one.
    """
    return str(error.orig) if error.orig is not None else ""
