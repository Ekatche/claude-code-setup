import json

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
