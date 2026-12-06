import logging
import sys

from praison.logfmt import LogfmtFormatter


def _record(msg: str, *args: object, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("praison.app", logging.WARNING, __file__, 1, msg, args, None)
    record.created = 1780000000.123
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_plain_message() -> None:
    line = LogfmtFormatter().format(_record("ready"))
    assert line == "time=2026-05-28T20:26:40.123Z level=warning logger=praison.app msg=ready"


def test_quotes_and_escapes() -> None:
    line = LogfmtFormatter().format(_record('fetch failed for %s: "boom"', "u1"))
    assert line.endswith('msg="fetch failed for u1: \\"boom\\""')


def test_extra_fields_are_appended() -> None:
    line = LogfmtFormatter().format(_record("hit", user="u 1"))
    assert line.endswith('msg=hit user="u 1"')


def _fail() -> None:
    raise ValueError("bad")


def test_exception_is_one_line() -> None:
    record = _record("oops")
    try:
        _fail()
    except ValueError:
        record.exc_info = sys.exc_info()
    line = LogfmtFormatter().format(record)
    assert "\n" not in line
    assert "ValueError: bad" in line
