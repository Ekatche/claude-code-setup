"""Companies: one ERP file per run, written to HubSpot by `erp_id`."""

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
from lib.mapping import load_mapping, to_hubspot

FLOW = "companies"
MAPPING = "mappings/companies.json"
PATTERN = "incoming/companies*.csv"

logger = logging.getLogger(__name__)


def number(value: str) -> str:
    """Rewrite `1 200,50` as `1200.50`."""
    cleaned = "".join(value.split()).replace(",", ".")
    float(cleaned)  # raises ValueError when it is not a number
    return cleaned


CONVERT = {"ca_annuel": number}


def _set_aside(path: str, error: UnreadableFile) -> UnreadableFile:
    """Move an unreadable file out of the way and give the whole sentence to show."""
    if apply_mode():
        files.move(path, "failed")
        outcome = "the file was moved to failed/"
    else:
        outcome = "dry run: the file was left in place"
    where = "" if path in str(error) else f"{path}: "
    return UnreadableFile(f"{where}{error}; expected columns are in {MAPPING}; {outcome}")


def _report_rejects(rejects: list[tuple[int, str]]) -> None:
    """Log the first refused rows, and keep them all in a file when the run may write."""
    for line, reason in sorted(rejects)[:10]:
        logger.warning("%s: line %d refused: %s", FLOW, line, reason)
    if apply_mode():
        path = write_rejects(env("REJECTS_DIR", "var/rejects"), FLOW, sorted(rejects))
        if path:
            logger.warning("%s: every refused row is listed in %s", FLOW, path)


def run(client: httpx.Client | None = None) -> RunResult:
    """Take the oldest file, check it, map it, send it, and report."""
    started = time.monotonic()
    mapping = load_mapping(MAPPING)
    path = files.oldest(PATTERN)
    if path is None:
        logger.info("%s: no file matches %s", FLOW, PATTERN)
        return RunResult(0, 0, 0)
    logger.info("%s: reading %s", FLOW, path)
    try:
        rows = list(read_rows(files.read(path), {mapping.key_source, *mapping.fields}))
    except UnreadableFile as error:
        raise _set_aside(path, error) from None
    records, rejects, sent, folder = [], [], 0, "processed"
    for line, row in rows:
        try:
            records.append((line, to_hubspot(row, mapping, CONVERT)))
        except ValueError as error:
            rejects.append((line, str(error)))
    if apply_mode():
        try:
            with client or hubspot.client() as api:
                hubspot.check_portal(api)
                refused = hubspot.upsert(api, mapping.object, mapping.key_hubspot, records)
            if records and len(refused) == len(records):
                folder = "failed"  # a fault of the mapping or of HubSpot, not of one row
            files.move(path, folder)
        except Outage as error:
            raise Outage(f"{error}; {path} stays in place, the next run takes it again") from None
        sent = len(records) - len(refused)
        rejects += refused
    _report_rejects(rejects)
    result = RunResult(len(rows), sent, len(rejects))
    log_run(FLOW, result, started)
    if folder == "failed":
        raise SyncError(
            f"HubSpot refused every row of {path}: read the reasons in the rejects file, then "
            f"check {MAPPING} and the properties in HubSpot; the file was moved to failed/"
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
