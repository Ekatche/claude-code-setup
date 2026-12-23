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
from kit.transports.files import (
    MAX_FILE_BYTES,
    ArchiveFolder,
    FileTransport,
    RemoteFile,
    processed_since,
    ready_files,
    split_pattern,
)

# `<file name>@<first 12 hex of the file SHA-256>:<line>`; line 0 stands for the whole file.
_REF = re.compile(r"(?P<file>.+)@(?P<digest>[0-9a-f]{12}):(?P<line>\d+)", re.DOTALL)
_DIGEST_CHARS = 12
_TOO_LARGE = "file_too_large"
_SUPERSEDED = "newer_file_processed"
_WHOLE_FILE_CODES = frozenset(
    {"undecodable_file", "missing_header", "duplicate_header", "malformed_csv"}
)


@dataclass(frozen=True)
class _Taken:
    """A file of the last read, to archive when the run succeeds."""

    name: str
    folder: ArchiveFolder
    digest: str


@dataclass(frozen=True)
class _Chosen:
    """The one file of a run that had not been seen."""

    name: str
    data: bytes
    digest: str
    refusal: str | None


class CsvFileSource:
    """Read the ready files of a pattern, one unseen file per run.

    A backlog drains oldest first, so that a newer export never loses to an older one and the
    keys of two exports never meet in one batch. Files are archived once a run succeeds.
    """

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
        """See `RecordSource.read`. The window is ignored: the oldest file not yet seen is read.

        Files already seen, and files too large to be read, are all taken in the same run.
        """
        self._taken = []
        chosen: _Chosen | None = None
        listed = self._transport.list(self._pattern)
        for file in ready_files(listed, now=self._now(), min_age_seconds=self._min_age):
            if file.size > MAX_FILE_BYTES:
                yield self._refuse_unread(file)
            else:
                chosen = self._consider(file.name, chosen)
        if chosen is not None:
            yield from self._items(chosen)

    def read_refs(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read_refs`.

        A `:0` ref gives the current refusal of its file. Once the file is readable it gives
        every record of the file, each under its own ref; but nothing when the same content
        was processed since, and `newer_file_processed` when another file was: its values
        would overwrite newer ones.
        """
        wanted: dict[tuple[str, str], set[int]] = {}
        for ref in refs:
            if match := _REF.fullmatch(ref):
                lines = wanted.setdefault((match["file"], match["digest"]), set())
                lines.add(int(match["line"]))
        found: dict[str, list[SourceItem | RejectedItem]] = {}
        for (file, digest), lines in wanted.items():
            found.update(self._lines(file, digest, lines))
        given: set[str] = set()
        for ref in refs:
            for item in found.get(ref, [RejectedItem(ref, "source_gone")]):
                if item.ref not in given:
                    given.add(item.ref)
                    yield item

    def replay_batch(self, refs: Sequence[str]) -> list[str]:
        """See `RecordSource.replay_batch`: one whole file at a time, the oldest first.

        The keys of two exports must never meet in one batch.
        """
        whole = [ref for ref in refs if (match := _REF.fullmatch(ref)) and match["line"] == "0"]
        later = set(whole[1:])
        return [ref for ref in refs if ref not in later]

    def commit(self, *, success: bool) -> None:
        """Archive the files of the last read; a failed run keeps them.

        Only a processed file is remembered: a refused one is read again once its cause is
        fixed.
        """
        if not success:
            return
        while self._taken:
            taken = self._taken[0]
            self._transport.move(taken.name, taken.folder)
            if taken.folder == "processed":
                self._state.remember_file(self._flow_id, taken.digest, taken.name)
            del self._taken[0]

    def write_back(self, ref: str, target_id: str) -> None:
        """Refuse: a file that was read is never rewritten.

        Raises:
            TransportError: `write_back_unsupported`.
        """
        raise TransportError("write_back_unsupported")

    def _consider(self, name: str, chosen: _Chosen | None) -> _Chosen | None:
        """Queue a file for archiving if it was seen, or if the run has no file yet.

        Returns:
            The file of the run; any other unseen file stays in the inbox.
        """
        data = self._transport.read(name)
        digest = hashlib.sha256(data).hexdigest()
        if chosen is not None and digest == chosen.digest:  # a copy goes where its twin goes
            self._taken.append(_Taken(name, _archive(chosen.refusal), digest))
            return chosen
        if self._state.seen_file(self._flow_id, digest):
            self._taken.append(_Taken(name, "processed", digest))
            return chosen
        if chosen is not None:
            return chosen
        refusal = self._refusal(data)
        self._taken.append(_Taken(name, _archive(refusal), digest))
        return _Chosen(name, data, digest, refusal)

    def _refuse_unread(self, file: RemoteFile) -> RejectedItem:
        """Refuse a file over the size cap; its content is not read."""
        bare = file.name.rpartition("/")[2]
        digest = _unread_digest(bare, file.size)
        self._taken.append(_Taken(file.name, "failed", digest))
        return RejectedItem(f"{bare}@{digest[:_DIGEST_CHARS]}:0", _TOO_LARGE)

    def _items(self, chosen: _Chosen) -> Iterator[SourceItem | RejectedItem]:
        prefix = f"{chosen.name.rpartition('/')[2]}@{chosen.digest[:_DIGEST_CHARS]}"
        if chosen.refusal is not None:
            yield RejectedItem(f"{prefix}:0", chosen.refusal)
            return
        for row in self._rows(chosen.data):
            yield _item(f"{prefix}:{row.line}", row)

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
    ) -> dict[str, list[SourceItem | RejectedItem]]:
        """Give the items behind the named lines of one file, by ref; none when it is gone."""
        found = self._find(file, digest)
        if found is None:
            return {}
        archived, data, refusal = found
        prefix = f"{file}@{digest}"
        if refusal is not None:
            refs = [f"{prefix}:{line}" for line in lines]
            return {ref: [RejectedItem(ref, refusal)] for ref in refs}
        items = {
            f"{prefix}:{row.line}": _item(f"{prefix}:{row.line}", row)
            for row in self._rows(data)
            if 0 in lines or row.line in lines
        }
        behind = {ref: [item] for ref, item in items.items()}
        if 0 in lines:
            whole = f"{prefix}:0"
            behind[whole] = self._whole_file(whole, archived, data, list(items.values()))
        return behind

    def _whole_file(
        self, ref: str, archived: str, data: bytes, items: list[SourceItem | RejectedItem]
    ) -> list[SourceItem | RejectedItem]:
        """Give what the ref of a file that can now be read stands for; see `read_refs`."""
        if self._state.seen_file(self._flow_id, hashlib.sha256(data).hexdigest()):
            return []
        if processed_since(self._transport, archived, split_pattern(self._pattern)[1]):
            return [RejectedItem(ref, _SUPERSEDED)]
        return items

    def _find(self, file: str, digest: str) -> tuple[str, bytes, str | None] | None:
        """Look for a file in the archives, where its name is prefixed, then in the inbox.

        Returns:
            Its name there, its content and why it is refused as a whole, if it is; `None`
            when it is gone.
        """
        for folder in ("processed", "failed", self._inbox):
            for listed in self._transport.list(f"{folder}/*" if folder else "*"):
                name = listed.name.rpartition("/")[2]
                if name != file and not name.endswith(f"_{file}"):
                    continue
                if found := self._match(listed, file, digest):
                    return (listed.name, *found)
        return None

    def _match(self, listed: RemoteFile, file: str, digest: str) -> tuple[bytes, str | None] | None:
        """Give the content and refusal of a listed file, when it is the one of the ref."""
        if listed.size > MAX_FILE_BYTES:
            unread = _unread_digest(file, listed.size)
            return (b"", _TOO_LARGE) if unread.startswith(digest) else None
        data = self._transport.read(listed.name)
        if not hashlib.sha256(data).hexdigest().startswith(digest):
            return None
        return data, self._refusal(data)


def _archive(refusal: str | None) -> ArchiveFolder:
    return "processed" if refusal is None else "failed"


def _unread_digest(file: str, size: int) -> str:
    """Identify a file that is not read, by its name and size."""
    return hashlib.sha256(f"{file}:{size}".encode()).hexdigest()


def _item(ref: str, row: ParsedRow | RejectedRow) -> SourceItem | RejectedItem:
    if isinstance(row, RejectedRow):
        return RejectedItem(ref, row.reason)
    return SourceItem(ref, row.values)
