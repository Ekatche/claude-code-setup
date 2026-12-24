import json
import os
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from flows.from_hubspot import deals
from flows.to_hubspot import companies
from lib.config import ConfigError, Outage, RunResult, SyncError, UnreadableFile
from lib.csvfile import read_rows, write_rejects
from lib.state import read_cursor, write_cursor

SAMPLE = Path(__file__).parent / "fixtures" / "companies_sample.csv"
SINCE = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SYNC_WRITE_MODE", "SFTP_HOST", "HUBSPOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HUBSPOT_PORTAL_ID", "1")
    monkeypatch.setenv("FILE_ROOT", str(tmp_path))
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("REJECTS_DIR", str(tmp_path / "rejects"))


def _incoming(tmp_path: Path, name: str = "companies.csv") -> Path:
    path = tmp_path / "incoming" / name
    path.parent.mkdir(exist_ok=True)
    shutil.copy(SAMPLE, path)
    return path


def _api(
    handler: Callable[[httpx.Request], httpx.Response], calls: list[httpx.Request]
) -> httpx.Client:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/account-info/"):
            return httpx.Response(200, json={"portalId": 1})
        calls.append(request)
        return handler(request)

    return httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(answer))


def _written(request: httpx.Request) -> httpx.Response:
    inputs = json.loads(request.content)["inputs"]
    results = [{"objectWriteTraceId": item["objectWriteTraceId"]} for item in inputs]
    return httpx.Response(200, json={"results": results})


def _one_deal(request: httpx.Request) -> httpx.Response:
    properties = {"hs_object_id": "7", "dealname": "=Roof", "closedate": "2026-02-02T23:00:00Z"}
    return httpx.Response(
        200, json={"total": 1, "results": [{"id": "7", "properties": properties}]}
    )


def test_a_dry_run_sends_nothing_and_moves_nothing(tmp_path: Path) -> None:
    path, calls = _incoming(tmp_path), list[httpx.Request]()
    assert companies.run(_api(_written, calls)) == RunResult(read=3, sent=0, rejected=1)
    assert calls == []
    assert path.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["incoming"]


def test_an_apply_run_sends_moves_the_file_and_writes_the_rejects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    path, calls = _incoming(tmp_path), list[httpx.Request]()
    assert companies.run(_api(_written, calls)) == RunResult(read=3, sent=2, rejected=1)
    assert [len(json.loads(call.content)["inputs"]) for call in calls] == [2]
    assert not path.exists()
    assert (tmp_path / "processed" / "companies.csv").exists()
    [rejects] = (tmp_path / "rejects").iterdir()
    assert rejects.read_text().splitlines()[1:] == ['3,the key column "code_client" is empty']


def test_an_outage_leaves_the_file_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    path, calls = _incoming(tmp_path), list[httpx.Request]()
    down = _api(lambda request: httpx.Response(503, headers={"Retry-After": "0"}), calls)
    with pytest.raises(Outage, match="503 five times.*stays in place"):
        companies.run(down)
    assert len(calls) == 5
    assert path.exists()


def test_a_file_without_a_mapped_column_goes_to_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    path, calls = _incoming(tmp_path), list[httpx.Request]()
    path.write_text("code_client;raison_sociale;ca_annuel\nC001;Acme;1\n")
    with pytest.raises(UnreadableFile, match='companies.csv: column "ville" is missing.*failed/'):
        companies.run(_api(_written, calls))
    assert calls == []
    assert (tmp_path / "failed" / "companies.csv").exists()


def test_a_file_refused_entirely_goes_to_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    _incoming(tmp_path)
    refuse = _api(lambda request: httpx.Response(400, json={"category": "VALIDATION_ERROR"}), [])
    with pytest.raises(SyncError, match="every row of .* was refused.*moved to failed/"):
        companies.run(refuse)
    assert (tmp_path / "failed" / "companies.csv").exists()
    [rejects] = (tmp_path / "rejects").iterdir()
    assert len(rejects.read_text().splitlines()) == 4  # the header and the three rows


def test_a_file_changed_during_the_send_stays_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    path = _incoming(tmp_path)

    def replaced_meanwhile(request: httpx.Request) -> httpx.Response:
        path.write_text("code_client;raison_sociale;ville;ca_annuel\nC999;New;Lille;1\n")
        return _written(request)

    companies.run(_api(replaced_meanwhile, []))
    assert "C999" in path.read_text()
    assert not (tmp_path / "processed").exists()


def test_a_line_with_fewer_fields_makes_the_file_unreadable() -> None:
    cut_in_two = b"code_client;raison_sociale;ville\nC001;Acme\nSA;Lyon\n"
    with pytest.raises(UnreadableFile, match="line 2 has fewer fields than the header"):
        list(read_rows(cut_in_two, {"code_client"}))


def test_a_refused_row_cannot_run_as_a_formula(tmp_path: Path) -> None:
    path = write_rejects(str(tmp_path), "to_hubspot.test", [("=1+1", '@x;"y"')])
    assert path is not None
    assert Path(path).read_text().splitlines()[1:] == ['\'=1+1,"\'@x;""y"""']


def test_the_oldest_file_is_taken_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    newer, older = _incoming(tmp_path, "companies_a.csv"), _incoming(tmp_path, "companies_b.csv")
    os.utime(newer, (2000, 2000))
    os.utime(older, (1000, 1000))
    companies.run(_api(_written, []))
    assert newer.exists()
    assert not older.exists()


def test_deals_writes_the_file_and_moves_the_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    write_cursor(deals.FLOW, SINCE)
    assert deals.run(client=_api(_one_deal, [])) == RunResult(read=1, sent=1, rejected=0)
    [output] = (tmp_path / "outgoing").iterdir()
    assert output.read_text().splitlines()[1] == "7;'=Roof;;2026-02-03"
    cursor = read_cursor(deals.FLOW)
    assert cursor is not None and cursor > SINCE


def test_deals_keeps_the_cursor_when_the_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    write_cursor(deals.FLOW, SINCE)
    (tmp_path / "outgoing").write_text("a file where the folder should be")
    with pytest.raises(Outage, match="the cursor did not move"):
        deals.run(client=_api(_one_deal, []))
    assert read_cursor(deals.FLOW) == SINCE


def test_deals_without_a_cursor_asks_for_since() -> None:
    with pytest.raises(ConfigError, match="from_hubspot.deals.*run once with --since"):
        deals.run(client=_api(_one_deal, []))


def test_deals_dry_run_rejects_bad_date(caplog: pytest.LogCaptureFixture) -> None:
    bad = {"hs_object_id": "7", "dealname": "Roof", "closedate": "not-a-date"}
    body = {"total": 1, "results": [{"id": "7", "properties": bad}]}
    client = _api(lambda request: httpx.Response(200, json=body), [])
    with caplog.at_level("WARNING"):
        assert deals.run(since=SINCE, client=client) == RunResult(read=1, sent=0, rejected=1)
    assert 'record 7 refused: column "date_cloture"' in caplog.text
    assert "not-a-date" not in caplog.text


def test_an_expected_error_prints_one_line_and_no_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SYNC_WRITE_MODE", "apply")
    _incoming(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        companies.main()
    assert stopped.value.code == 1
    [line] = capsys.readouterr().err.splitlines()
    assert line.startswith(
        "ERROR to_hubspot.companies: environment variable HUBSPOT_TOKEN is not set"
    )
    assert "Traceback" not in line
