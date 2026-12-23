"""`RecordSource` over the CSV files of a file transport."""

import hashlib
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime

from kit.contracts.models import MappingFile, Source
from kit.errors import TransportError
from kit.runner.ports import RejectedItem, SourceItem
from kit.state.port import StateStore
from kit.transports.csv_reader import ParsedRow, RejectedRow, read_csv, read_header
from kit.transports.files import ArchiveFolder, FileTransport, ready_files, split_pattern

# `<file name>@<first 12 hex of the file SHA-256>:<line>`; line 0 stands for the whole file.
_REF = re.compile(r"(?P<file>.+)@(?P<digest>[0-9a-f]{12}):(?P<line>\d+)", re.DOTALL)
_DIGEST_CHARS = 12
_WHOLE_FILE_CODES = frozenset(
    {"undecodable_file", "missing_header", "duplicate_header", "malformed_csv"}
)


@dataclass(frozen=True)
class _Taken:
    """A file of the last read, to archive when the run succeeds."""

    name: str
    folder: ArchiveFolder
    digest: str


class CsvFileSource:
    """Read the ready files of a pattern, and archive them once a run succeeds."""

    def __init__(
        self,
        transport: FileTransport,
        source: Source,
        state: StateStore,
        *,
        flow_id: str,
        mapping: MappingFile,
        now: Callable[[], datetime],
    ) -> None:
        """Prepare the source.

        Args:
            transport: Where the files are.
            source: Source block of the flow.
            state: Memory of the files already processed.
            flow_id: Flow the files belong to.
            mapping: Mapping of the flow: a file must hold every column it reads.
            now: Current time, timezone aware.

        Raises:
            TransportError: `invalid_pattern`.
        """
        self._transport = transport
        self._pattern = source.pattern or ""
        self._inbox = split_pattern(self._pattern)[0]
        self._encoding = source.encoding
        self._delimiter = source.delimiter
        self._min_age = source.min_age_seconds
        self._state = state
        self._flow_id = flow_id
        owned = (rule.erp for rule in mapping.fields if rule.owner == "erp")
        self._columns = frozenset((mapping.key.erp, *owned))
        self._now = now
        self._taken: list[_Taken] = []

    def read(self, since: datetime | None, until: datetime) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read`. The window is ignored: every file not yet seen is read."""
        self._taken = []
        digests: set[str] = set()
        listed = self._transport.list(self._pattern)
        for file in ready_files(listed, now=self._now(), min_age_seconds=self._min_age):
            data = self._transport.read(file.name)
            digest = hashlib.sha256(data).hexdigest()
            if digest in digests or self._state.seen_file(self._flow_id, digest):
                self._taken.append(_Taken(file.name, "processed", digest))
                continue
            digests.add(digest)
            refusal = self._refusal(data)
            folder: ArchiveFolder = "processed" if refusal is None else "failed"
            self._taken.append(_Taken(file.name, folder, digest))
            prefix = f"{file.name.rpartition('/')[2]}@{digest[:_DIGEST_CHARS]}"
            if refusal is not None:
                yield RejectedItem(f"{prefix}:0", refusal)
                continue
            for row in self._rows(data):
                yield _item(f"{prefix}:{row.line}", row)

    def read_refs(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read_refs`.

        A `:0` ref gives the current refusal of its file; once the file is readable it names
        no record any more and gives `source_gone`.
        """
        wanted: dict[tuple[str, str], set[int]] = {}
        for ref in refs:
            if match := _REF.fullmatch(ref):
                lines = wanted.setdefault((match["file"], match["digest"]), set())
                lines.add(int(match["line"]))
        found: dict[str, SourceItem | RejectedItem] = {}
        for (file, digest), lines in wanted.items():
            found.update(self._lines(file, digest, lines))
        for ref in refs:
            yield found.get(ref, RejectedItem(ref, "source_gone"))

    def commit(self, *, success: bool) -> None:
        """Archive the files of the last read and remember them; a failed run keeps them."""
        if not success:
            return
        while self._taken:
            taken = self._taken[0]
            self._transport.move(taken.name, taken.folder)
            self._state.remember_file(self._flow_id, taken.digest, taken.name)
            del self._taken[0]

    def write_back(self, ref: str, target_id: str) -> None:
        """Refuse: a file that was read is never rewritten.

        Raises:
            TransportError: `write_back_unsupported`.
        """
        raise TransportError("write_back_unsupported")

    def _rows(self, data: bytes) -> Iterator[ParsedRow | RejectedRow]:
        return read_csv(data, encoding=self._encoding, delimiter=self._delimiter)

    def _refusal(self, data: bytes) -> str | None:
        """Read a whole file once, so that a bad one yields none of its rows."""
        try:
            columns = read_header(data, encoding=self._encoding, delimiter=self._delimiter)
            for _ in self._rows(data):
                pass
        except TransportError as error:
            code = str(error).partition(":")[0]
            if code not in _WHOLE_FILE_CODES:
                raise
            return code
        return None if self._columns <= set(columns) else "missing_column"

    def _lines(
        self, file: str, digest: str, lines: set[int]
    ) -> dict[str, SourceItem | RejectedItem]:
        """Give the items of the named lines of one file, by ref; none when it is gone."""
        data = self._find(file, digest)
        if data is None:
            return {}
        prefix = f"{file}@{digest}"
        refusal = self._refusal(data)
        if refusal is not None:
            return {f"{prefix}:{line}": RejectedItem(f"{prefix}:{line}", refusal) for line in lines}
        return {
            f"{prefix}:{row.line}": _item(f"{prefix}:{row.line}", row)
            for row in self._rows(data)
            if row.line in lines
        }

    def _find(self, file: str, digest: str) -> bytes | None:
        """Look for a content in the archives, where its name is prefixed, then in the inbox."""
        for folder in ("processed", "failed", self._inbox):
            for listed in self._transport.list(f"{folder}/*" if folder else "*"):
                name = listed.name.rpartition("/")[2]
                if name != file and not name.endswith(f"_{file}"):
                    continue
                data = self._transport.read(listed.name)
                if hashlib.sha256(data).hexdigest().startswith(digest):
                    return data
        return None


def _item(ref: str, row: ParsedRow | RejectedRow) -> SourceItem | RejectedItem:
    if isinstance(row, RejectedRow):
        return RejectedItem(ref, row.reason)
    return SourceItem(ref, row.values)
