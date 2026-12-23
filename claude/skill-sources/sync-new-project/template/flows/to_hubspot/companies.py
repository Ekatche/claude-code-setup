"""ERP to HubSpot, companies: one ERP file per run, written to HubSpot by `erp_id`."""

import logging
import sys
import time

import httpx

from lib import files, hubspot
from lib.config import (
    Outage,
    RunResult,
    SyncError,
    UnreadableFile,
    apply_mode,
    env,
    log_run,
    setup_logging,
)
from lib.csvfile import read_rows, write_rejects
from lib.mapping import Mapping, load_mapping, to_hubspot

FLOW = "to_hubspot.companies"
MAPPING = "mappings/to_hubspot/companies.json"
PATTERN = "incoming/companies*.csv"

logger = logging.getLogger(__name__)

Record = tuple[int, dict[str, str]]
Reject = tuple[int, str]


def number(value: str) -> str:
    """Rewrite a French number, `1 200,50`, as `1200.50`: a comma is always the decimal sign."""
    cleaned = "".join(value.split()).replace(",", ".")
    float(cleaned)  # raises ValueError when it is not a number
    return cleaned


# Source column to the function that rewrites its value.
CONVERT = {"ca_annuel": number}


def _set_aside(path: str, error: UnreadableFile) -> UnreadableFile:
    """Move an unreadable file out of the way and give the whole sentence to show."""
    if apply_mode():
        files.move(path, "failed")
        outcome = "the file was moved to failed/"
    else:
        outcome = "dry run: the file was left in place"
    where = "" if path in str(error) else f"{path}: "
    return UnreadableFile(f"{where}{error}; {outcome}")


def _put_away(path: str, data: bytes, folder: str) -> str:
    """Move the file in apply mode, unless the ERP changed it during the run; say what was done."""
    if not apply_mode():
        return "dry run: the file was left in place"
    if files.read(path) != data:
        outcome = "the file changed during the run: it stays in place, the next run takes it again"
        logger.warning("%s: %s", FLOW, outcome)
        return outcome
    files.move(path, folder)
    return f"the file was moved to {folder}/"


def _map(
    rows: list[tuple[int, dict[str, str]]], mapping: Mapping
) -> tuple[list[Record], list[Reject]]:
    """Turn the rows into HubSpot records; a row that cannot be mapped is refused with its line."""
    records, rejects = [], []
    for line, row in rows:
        try:
            records.append((line, to_hubspot(row, mapping, CONVERT)))
        except ValueError as error:
            rejects.append((line, str(error)))
    return records, rejects


def _report_rejects(rejects: list[tuple[int, str]]) -> None:
    """Log the first refused rows, and keep them all in a file when the run may write."""
    for line, reason in sorted(rejects)[:10]:
        logger.warning("%s: line %d refused: %s", FLOW, line, reason)
    if apply_mode():
        path = write_rejects(env("REJECTS_DIR", "var/rejects"), FLOW, sorted(rejects))
        if path:
            logger.warning("%s: every refused row is listed in %s", FLOW, path)


def run(client: httpx.Client | None = None) -> RunResult:
    """Take the oldest file, check it, map it, send it, put it away and report."""
    started = time.monotonic()
    mapping = load_mapping(MAPPING, converted=CONVERT)
    path = files.oldest(PATTERN)
    if path is None:
        logger.info("%s: no file matches %s", FLOW, PATTERN)
        return RunResult(0, 0, 0)
    logger.info("%s: reading %s", FLOW, path)
    try:
        data = files.read(path)
        rows = list(read_rows(data, {mapping.key_source, *mapping.fields}))
    except UnreadableFile as error:
        raise _set_aside(path, error) from None
    records, rejects = _map(rows, mapping)
    sent = 0
    try:
        if apply_mode():
            with client or hubspot.client() as api:
                hubspot.check_portal(api)
                refused = hubspot.upsert(api, mapping.object, mapping.key_hubspot, records)
            sent = len(records) - len(refused)
            rejects += refused
        _report_rejects(rejects)
        nothing_passed = bool(rows) and len(rejects) == len(rows)
        outcome = _put_away(path, data, "failed" if nothing_passed else "processed")
    except Outage as error:
        raise Outage(f"{error}; {path} stays in place, the next run takes it again") from None
    result = RunResult(len(rows), sent, len(rejects))
    log_run(FLOW, result, started)
    if nothing_passed:
        raise SyncError(
            f"every row of {path} was refused: read the reasons, then check the export, "
            f"{MAPPING} and the properties in HubSpot; {outcome}"
        )
    return result


def main() -> None:
    """Run once from the command line."""
    setup_logging()
    try:
        run()
    except SyncError as error:
        print(f"ERROR {FLOW}: {error}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
