"""CSV content: read source rows, build output files and rejects files."""

import csv
import io
from collections.abc import Collection, Iterable, Iterator, Sequence
from datetime import datetime
from pathlib import Path

from lib.config import SyncError, UnreadableFile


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
        raise UnreadableFile(f"column {names} is missing from the header: the mapping expects it")


def read_rows(data: bytes, required: Collection[str]) -> Iterator[tuple[int, dict[str, str]]]:
    """Give the rows of a CSV file with their line number. The separator is `;` or `,`.

    Raises `UnreadableFile` when the content is not UTF-8, has no header, lacks one of the
    `required` columns, or holds a line with more or fewer fields than the header.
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
            extra = any(cells[len(header) :])
            if extra or (any(cells) and len(cells) < len(header)):
                # Padding a short line would shift its values into the wrong columns.
                raise UnreadableFile(
                    f"line {start} has {'more' if extra else 'fewer'} fields than the header: a "
                    "separator or a line break inside a value must be quoted in the export"
                )
            if any(cells):
                yield start, dict(zip(header, cells, strict=False))
            start = reader.line_num + 1
    except csv.Error:
        raise UnreadableFile(
            f"line {reader.line_num} is not valid CSV: check the quotes of the export"
        ) from None


# The signs that start a formula, with their full-width forms.
_FORMULA_SIGNS = ("=", "+", "-", "@", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def _no_formula(value: str) -> str:
    """Keep a spreadsheet from running a cell as a formula; a number such as -12.5 is kept."""
    if not value.lstrip().startswith(_FORMULA_SIGNS):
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
    """Disarm a formula, and quote only when CSV needs it, so that reasons stay easy to read."""
    value = _no_formula(value)
    if any(sign in value for sign in ",;\n\r") or value.startswith('"'):
        return '"' + value.replace('"', '""') + '"'
    return value


def write_rejects(folder: str, flow: str, rejects: Sequence[tuple[int | str, str]]) -> str | None:
    """Write the refused rows as `ref,reason` and give the file path, or `None` if there are none.

    `ref` is a line number or a record id; the reason is in plain words.
    """
    if not rejects:
        return None
    path = Path(folder) / f"{flow}-{datetime.now():%Y%m%d-%H%M%S}.csv"
    lines = ["ref,reason", *(f"{_cell(str(ref))},{_cell(reason)}" for ref, reason in rejects)]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as error:
        raise SyncError(
            f"the rejects file cannot be written in {folder} ({type(error).__name__}): check "
            "REJECTS_DIR and the disk"
        ) from None
    return str(path)
