"""HubSpot to ERP, deals: the deals modified since the last run, written to one ERP file."""

import argparse
import logging
import sys
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from lib import files, hubspot
from lib.config import (
    ConfigError,
    Outage,
    RunResult,
    SyncError,
    apply_mode,
    env,
    log_run,
    setup_logging,
)
from lib.csvfile import write_rejects, write_rows
from lib.mapping import Mapping, load_mapping, to_erp
from lib.state import read_cursor, write_cursor

FLOW = "from_hubspot.deals"
PREFIX = "deals"
MAPPING = "mappings/from_hubspot/deals.json"
# HubSpot search lags behind the writes: each run goes back a little, a deal may be sent twice.
OVERLAP = timedelta(minutes=5)

logger = logging.getLogger(__name__)


# HubSpot stores a date in UTC; the ERP reads the day in this zone.
TIMEZONE = ZoneInfo("Europe/Paris")


def day(value: str) -> str:
    """Give the local day of a HubSpot date: `2026-01-30T23:00:00Z` is 2026-01-31 in Paris."""
    return datetime.fromisoformat(value).astimezone(TIMEZONE).date().isoformat() if value else ""


# Source column to the function that rewrites its value.
CONVERT = {"date_cloture": day}


def _convert(row: dict[str, str]) -> str | None:
    """Convert a row in place; return a plain error without the value when one fails."""
    for column, convert in CONVERT.items():
        try:
            row[column] = convert(row[column])
        except ValueError:
            return f'column "{column}" holds a value that cannot be converted'
    return None


def _rows(
    records: list[dict[str, str | None]], mapping: Mapping
) -> tuple[list[dict[str, str]], list[tuple[str, str]]]:
    """Turn the deals into file rows; a bad or keyless deal is refused."""
    rows, rejects = [], []
    for properties in records:
        row = to_erp(properties, mapping)
        ref = properties["hs_object_id"] or "?"
        if not row[mapping.key_erp]:
            rejects.append((ref, f'the key property "{mapping.key_hubspot}" is empty'))
        elif error := _convert(row):
            rejects.append((ref, error))
        else:
            rows.append(row)
    return rows, rejects


def _report_rejects(rejects: list[tuple[str, str]]) -> None:
    """Log the first refused records, and keep them all in a file when the run may write."""
    for ref, reason in rejects[:10]:
        logger.warning("%s: record %s refused: %s", FLOW, ref, reason)
    if apply_mode():
        path = write_rejects(env("REJECTS_DIR", "var/rejects"), FLOW, rejects)
        if path:
            logger.warning("%s: %d deals refused, listed in %s", FLOW, len(rejects), path)


def run(since: datetime | None = None, client: httpx.Client | None = None) -> RunResult:
    """Read the modified deals, write the file, then move the cursor."""
    started = time.monotonic()
    mapping = load_mapping(MAPPING, converted=CONVERT)
    since = since or read_cursor(FLOW)
    if since is None:
        raise ConfigError(f"no cursor yet for {FLOW}: run once with --since 2026-01-01T00:00:00Z")
    now = datetime.now(UTC)
    wanted = list(dict.fromkeys(["hs_object_id", mapping.key_hubspot, *mapping.fields.values()]))
    try:
        with client or hubspot.client() as api:
            hubspot.check_portal(api)
            records = list(hubspot.modified_since(api, mapping.object, wanted, since))
        rows, rejects = _rows(records, mapping)
        if apply_mode() and rows:
            columns = [mapping.key_erp, *mapping.fields]
            path = f"outgoing/{PREFIX}-{now:%Y%m%d-%H%M%S}.csv"
            files.write(path, write_rows(columns, rows))
            logger.info("%s: wrote %s", FLOW, path)
        _report_rejects(rejects)
        if apply_mode():
            write_cursor(FLOW, now - OVERLAP)
    except Outage as error:
        raise Outage(
            f"{error}; the cursor did not move, the next run takes the same deals"
        ) from None
    result = RunResult(len(records), len(rows) if apply_mode() else 0, len(rejects))
    log_run(FLOW, result, started)
    return result


def _date(text: str) -> datetime:
    """Read the value of `--since`; a date without a time zone is taken as UTC."""
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        raise ConfigError("--since is not a date: write it as 2026-01-01T00:00:00Z") from None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def main() -> None:
    """Run once from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", help="export the deals modified since this date")
    arguments = parser.parse_args()
    setup_logging()
    try:
        run(_date(arguments.since) if arguments.since else None)
    except SyncError as error:
        print(f"ERROR {FLOW}: {error}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
