"""CSV parsing into source rows. Errors name lines and counts, never cell content."""

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass

from kit.contracts.models import SourceRow
from kit.errors import TransportError


@dataclass(frozen=True, slots=True)
class ParsedRow:
    """A data row and the 1-based line of the file where it starts."""

    line: int
    values: SourceRow


@dataclass(frozen=True, slots=True)
class RejectedRow:
    """A data row that cannot be read: its first line and a stable snake_case code."""

    line: int
    reason: str


def read_csv(data: bytes, *, encoding: str, delimiter: str) -> Iterator[ParsedRow | RejectedRow]:
    """Parse a CSV file whose first non-blank line is the header.

    Args:
        data: Content of the file.
        encoding: Codec of the file.
        delimiter: Cell separator.

    Returns:
        The data rows. Blank lines are skipped and empty cells are `None`. A row whose cell count
        differs from the header's is a `RejectedRow`; the rows after it are still read.

    Raises:
        TransportError: The file cannot be decoded, has no usable header or is not valid CSV.
    """
    columns, records = _open(data, encoding, delimiter)
    return (_parse_row(line, cells, columns) for line, cells in records)


def read_header(data: bytes, *, encoding: str, delimiter: str) -> list[str]:
    """Give the column names of a CSV file; see `read_csv` for the arguments and the errors."""
    return _open(data, encoding, delimiter)[0]


def _open(
    data: bytes, encoding: str, delimiter: str
) -> tuple[list[str], Iterator[tuple[int, list[str]]]]:
    """Decode a file and check its header; give the columns and the records left to read."""
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        raise TransportError("undecodable_file") from None
    # `newline=""` leaves line ends to the parser, quoted ones included.
    stream = io.StringIO(text.removeprefix("\ufeff"), newline="")
    records = _records(stream, delimiter)
    header = next(records, None)
    if header is None:
        raise TransportError("missing_header")
    columns = header[1]
    if len(set(columns)) != len(columns):
        raise TransportError("duplicate_header")
    return columns, records


def _records(stream: io.StringIO, delimiter: str) -> Iterator[tuple[int, list[str]]]:
    """Yield every non-blank record with its first line."""
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    start = 1
    try:
        for cells in reader:
            if cells:
                yield start, cells
            start = reader.line_num + 1
    except csv.Error:
        raise TransportError(f"malformed_csv: line {start}") from None


def _parse_row(line: int, cells: list[str], columns: list[str]) -> ParsedRow | RejectedRow:
    # A short row may be a line cut by a truncated upload: never read it as empty values.
    if len(cells) != len(columns):
        return RejectedRow(line, "malformed_row")
    return ParsedRow(line, {name: cell or None for name, cell in zip(columns, cells)})
