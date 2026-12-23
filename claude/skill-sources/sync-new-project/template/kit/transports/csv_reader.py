"""CSV parsing into source rows. Errors name lines and counts, never cell content."""

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass

from kit.contracts.models import SourceRow
from kit.errors import RowRejected, TransportError


@dataclass(frozen=True, slots=True)
class ParsedRow:
    """A data row and the 1-based line of the file where it starts."""

    line: int
    values: SourceRow


def read_csv(data: bytes, *, encoding: str, delimiter: str) -> Iterator[ParsedRow]:
    """Parse a CSV file whose first non-blank line is the header.

    Args:
        data: Content of the file.
        encoding: Codec of the file.
        delimiter: Cell separator.

    Returns:
        The data rows. Blank lines are skipped; empty and missing cells are `None`.

    Raises:
        TransportError: The file cannot be decoded, has no usable header or is not valid CSV.
        RowRejected: While iterating, a row has more cells than the header. Iteration ends there.
    """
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
    return (_parse_row(line, cells, columns) for line, cells in records)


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


def _parse_row(line: int, cells: list[str], columns: list[str]) -> ParsedRow:
    if len(cells) > len(columns):
        detail = f"line {line}: {len(cells)} cells for {len(columns)} columns"
        raise RowRejected("malformed_row", detail)
    padded = cells + [""] * (len(columns) - len(cells))
    return ParsedRow(line, {name: cell or None for name, cell in zip(columns, padded)})
