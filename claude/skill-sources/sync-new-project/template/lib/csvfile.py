"""CSV content: read source rows, build output files and rejects files."""

import csv
import io
from collections.abc import Collection, Iterable, Iterator, Sequence
from datetime import datetime
from itertools import zip_longest
from pathlib import Path

from lib.config import UnreadableFile


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        line = data.count(b"\n", 0, error.start) + 1
        raise UnreadableFile(
            f"the file is not UTF-8 (line {line}): export it again in UTF-8"
        ) from None


def _check_header(header: list[str], required: Collection[str]) -> None:
    if not any(header):
        raise UnreadableFile("the file has no header line: check the export")
    if len(set(header)) != len(header):
        raise UnreadableFile("the header names a column twice: fix the export")
    missing = [name for name in required if name not in header]
    if missing:
        names = ", ".join(f'"{name}"' for name in sorted(missing))
        raise UnreadableFile(f"column {names} is missing from the header")


def read_rows(data: bytes, required: Collection[str]) -> Iterator[tuple[int, dict[str, str]]]:
    """Give the rows of a CSV file with their line number. The separator is `;` or `,`.

    Args:
        data: File content, UTF-8 with or without BOM.
        required: Columns the header must hold.

    Raises:
        UnreadableFile: Not UTF-8, no header, a required column is missing, or a line is broken.
    """
    text = _decode(data)
    first = text.split("\n", 1)[0]
    delimiter = ";" if first.count(";") >= first.count(",") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        header = [name.strip() for name in next(reader, [])]
        _check_header(header, required)
        start = reader.line_num + 1
        for cells in reader:
            if any(cells[len(header) :]):
                raise UnreadableFile(
                    f"line {start} has more fields than the header: fix the quoting of the export"
                )
            if any(cells):
                yield start, dict(zip_longest(header, cells[: len(header)], fillvalue=""))
            start = reader.line_num + 1
    except csv.Error:
        raise UnreadableFile(
            f"line {reader.line_num} is not valid CSV: check the quotes of the export"
        ) from None


def _no_formula(value: str) -> str:
    """Keep a spreadsheet from running a cell as a formula; a number such as -12.5 is kept."""
    if value[:1] not in ("=", "+", "-", "@", "\t", "\r"):
        return value
    try:
        float(value)
    except ValueError:
        return "'" + value
    return value


def write_rows(columns: Sequence[str], rows: Iterable[dict[str, str]]) -> bytes:
    """Build a `;` separated UTF-8 file; a text cell that looks like a formula gets a `'`."""
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=columns, delimiter=";")
    writer.writeheader()
    writer.writerows({name: _no_formula(cell) for name, cell in row.items()} for row in rows)
    return text.getvalue().encode("utf-8")


def _cell(value: str) -> str:
    """Quote a rejects cell only when CSV needs it, so that reasons stay easy to read."""
    if "," in value or "\n" in value or value.startswith('"'):
        return '"' + value.replace('"', '""') + '"'
    return value


def write_rejects(folder: str, flow: str, rejects: Sequence[tuple[int | str, str]]) -> str | None:
    """Write the refused rows as `ref,reason` and give the file path, or `None` if there are none.

    Args:
        folder: Folder of the rejects files.
        flow: Flow name, used in the file name.
        rejects: Line number or record id, and the reason in plain words.
    """
    if not rejects:
        return None
    path = Path(folder) / f"{flow}-{datetime.now():%Y%m%d-%H%M%S}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["ref,reason", *(f"{_cell(str(ref))},{_cell(reason)}" for ref, reason in rejects)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)
