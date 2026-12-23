import json
import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple
from uuid import UUID

import pytest

from kit.observability.log import get_logger, redact


def test_redact_masks_sensitive_keys_and_drops_payloads() -> None:
    out = redact(
        {
            "flow": "f1",
            "authorization": "Bearer abc",
            "token": "abc",
            "password": "p",
            "payload": {"email": "a@b.c"},
            "rows": 3,
        }
    )
    assert out == {
        "flow": "f1",
        "authorization": "***",
        "token": "***",
        "password": "***",
        "payload": "***",
        "rows": 3,
    }


def test_redact_matches_substrings_case_insensitively() -> None:
    out = redact({"X-API-Key": "k", "Set-Cookie": "c", "response_body": "b"})
    assert out == {"X-API-Key": "***", "Set-Cookie": "***", "response_body": "***"}


def test_logger_emits_one_json_object_per_line(capsys: pytest.CaptureFixture[str]) -> None:
    get_logger("t").info("run_done", extra={"fields": {"flow": "f1", "token": "x"}})
    line = json.loads(capsys.readouterr().out.strip())
    assert line["event"] == "run_done" and line["flow"] == "f1" and line["token"] == "***"
    assert line["level"] == "INFO" and line["logger"] == "t"
    assert line["timestamp"].endswith("+00:00")


def test_getting_a_logger_twice_does_not_duplicate_lines(
    capsys: pytest.CaptureFixture[str],
) -> None:
    get_logger("twice")
    get_logger("twice").info("once")
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_fields_cannot_override_the_base_keys(capsys: pytest.CaptureFixture[str]) -> None:
    get_logger("base").info("real", extra={"fields": {"event": "fake", "level": "fake"}})
    line = json.loads(capsys.readouterr().out)
    assert (line["event"], line["level"]) == ("real", "INFO")


def test_redact_masks_sensitive_keys_at_any_depth() -> None:
    assert redact({"ctx": {"token": "x", "n": 1}}) == {"ctx": {"token": "***", "n": 1}}
    assert redact({"items": [{"password": "p"}, 2]}) == {"items": [{"password": "***"}, 2]}
    assert redact({"pair": ({1: {"secret": "s"}},)}) == {"pair": [{"1": {"secret": "***"}}]}


def test_exception_is_logged_by_type_and_stack_without_its_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    try:
        raise ValueError("secret-value-123")
    except ValueError:
        get_logger("exc").exception("run_failed")
    out = capsys.readouterr().out
    line = json.loads(out)
    assert line["error_type"] == "ValueError"
    assert line["stack"][-1].startswith("test_log.py:")
    assert line["stack"][-1].endswith(
        " in test_exception_is_logged_by_type_and_stack_without_its_message"
    )
    assert "secret-value-123" not in out


def test_known_safe_types_are_serialized(capsys: pytest.CaptureFixture[str]) -> None:
    fields = {
        "at": datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        "day": date(2026, 1, 2),
        "amount": Decimal("1.50"),
        "id": UUID(int=1),
        "file": Path("in/a.csv"),
    }
    get_logger("types").info("typed", extra={"fields": fields})
    line = json.loads(capsys.readouterr().out)
    assert {name: line[name] for name in fields} == {
        "at": "2026-01-02T03:04:05+00:00",
        "day": "2026-01-02",
        "amount": "1.50",
        "id": "00000000-0000-0000-0000-000000000001",
        "file": "in/a.csv",
    }


class _Leaky:
    def __str__(self) -> str:
        return "secret-value-123"


def test_unknown_object_is_logged_as_its_type_name(capsys: pytest.CaptureFixture[str]) -> None:
    get_logger("leak").info("seen", extra={"fields": {"obj": _Leaky()}})
    out = capsys.readouterr().out
    assert json.loads(out)["obj"] == "<_Leaky>"
    assert "secret-value-123" not in out


def test_root_handlers_receive_nothing_from_a_kit_logger() -> None:
    received: list[logging.LogRecord] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            received.append(record)

    root = logging.getLogger()
    collector = _Collector()
    root.addHandler(collector)
    try:
        try:
            raise ValueError("secret-value-123")
        except ValueError:
            get_logger("t").exception("run_failed")
    finally:
        root.removeHandler(collector)
    assert received == []


def test_non_string_nested_keys_are_written_as_strings(
    capsys: pytest.CaptureFixture[str],
) -> None:
    get_logger("keys").info("keyed", extra={"fields": {"ctx": {UUID(int=1): "v"}}})
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["ctx"] == {"00000000-0000-0000-0000-000000000001": "v"}


def test_formatter_failure_reports_its_type_without_leaking_the_exception(
    capsys: pytest.CaptureFixture[str],
) -> None:
    loop: list[object] = []
    loop.append(loop)
    try:
        raise ValueError("secret-value-123")
    except ValueError:
        get_logger("broken").exception("run_failed", extra={"fields": {"loop": loop}})
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {
        "event": "run_failed",
        "level": "ERROR",
        "logger": "broken",
        "format_error": "RecursionError",
    }
    assert "secret-value-123" not in captured.out + captured.err


class _Credentials(NamedTuple):
    token: str


def test_named_tuple_fields_are_redacted_by_name() -> None:
    assert redact({"c": _Credentials("tok-in-clear")}) == {"c": {"token": "***"}}
