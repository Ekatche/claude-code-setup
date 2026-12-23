"""How the CSV files of a flow are read, and how their records are named. No I/O."""

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass

from kit.errors import TransportError
from kit.runner.ports import RejectedItem, SourceItem
from kit.transports.csv_reader import ParsedRow, RejectedRow, read_csv, read_header

# A ref is `<file name>@<first 12 hex of the file SHA-256>:<line>`; line 0 is the whole file.
DIGEST_CHARS = 12
TOO_LARGE = "file_too_large"
_WHOLE_FILE_CODES = frozenset(
    {"undecodable_file", "missing_header", "duplicate_header", "malformed_csv"}
)


@dataclass(frozen=True)
class CsvFormat:
    """What the flow expects of its files.

    Attributes:
        encoding: Encoding of the files.
        delimiter: Column separator.
        columns: Columns a file must hold.
    """

    encoding: str
    delimiter: str
    columns: frozenset[str]

    def rows(self, data: bytes) -> Iterator[ParsedRow | RejectedRow]:
        """Give the rows of a file."""
        return read_csv(data, encoding=self.encoding, delimiter=self.delimiter)

    def refusal(self, data: bytes) -> str | None:
        """Read a whole file once, so that a bad one yields none of its rows."""
        try:
            columns = read_header(data, encoding=self.encoding, delimiter=self.delimiter)
            for _ in self.rows(data):
                pass
        except TransportError as error:
            code = str(error).partition(":")[0]
            if code not in _WHOLE_FILE_CODES:
                raise
            return code
        return None if self.columns <= set(columns) else "missing_column"


def unread_digest(file: str, size: int) -> str:
    """Identify a file that is not read, by its name and size."""
    return hashlib.sha256(f"{file}:{size}".encode()).hexdigest()


def row_item(ref: str, row: ParsedRow | RejectedRow) -> SourceItem | RejectedItem:
    """Give the item of one row."""
    if isinstance(row, RejectedRow):
        return RejectedItem(ref, row.reason)
    return SourceItem(ref, row.values)
