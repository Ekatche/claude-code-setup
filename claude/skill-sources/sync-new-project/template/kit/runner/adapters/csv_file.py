"""`RecordSource` over the CSV files of a file transport."""

import hashlib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime

from kit.contracts.models import MappingFile, Source
from kit.errors import TransportError
from kit.runner.adapters.csv_archives import CsvArchives
from kit.runner.adapters.csv_format import (
    DIGEST_CHARS,
    TOO_LARGE,
    CsvFormat,
    row_item,
    unread_digest,
)
from kit.runner.adapters.csv_replay import CsvReplay
from kit.runner.ports import RejectedItem, SourceItem
from kit.state.port import StateStore
from kit.transports.files import (
    MAX_FILE_BYTES,
    ArchiveFolder,
    FileTransport,
    RemoteFile,
    ready_files,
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
        self._min_age = source.min_age_seconds
        self._state = state
        self._flow_id = flow_id
        owned = (rule.erp for rule in mapping.fields if rule.owner == "erp")
        columns = frozenset((mapping.key.erp, *owned))
        self._format = CsvFormat(source.encoding, source.delimiter, columns)
        archives = CsvArchives(
            transport, self._format, state, flow_id=flow_id, pattern=self._pattern
        )
        self._archives = archives
        self._replay = CsvReplay(archives, self._format)
        self._now = now
        self._taken: list[_Taken] = []
        self._reading: str | None = None  # digest of the file of the run, once it can be read

    def read(self, since: datetime | None, until: datetime) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read`. The window is ignored: the oldest file not yet seen is read.

        Files already seen, and files too large to be read, are all taken in the same run.
        """
        self._taken = []
        self._reading = None
        self._replay.forget()
        chosen: _Chosen | None = None
        listed = self._transport.list(self._pattern)
        for file in ready_files(listed, now=self._now(), min_age_seconds=self._min_age):
            if file.size > MAX_FILE_BYTES:
                yield self._refuse_unread(file)
            else:
                chosen = self._consider(file.name, chosen)
        if chosen is not None:
            self._reading = chosen.digest if chosen.refusal is None else None
            yield from self._items(chosen)

    def read_refs(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read_refs` and `CsvReplay.read`."""
        return self._replay.read(refs)

    def replay_batch(self, refs: Sequence[str]) -> list[str]:
        """See `RecordSource.replay_batch` and `CsvReplay.batch`."""
        self._taken = []
        self._reading = None
        return self._replay.batch(refs)

    def start_writing(self) -> None:
        """See `RecordSource.start_writing`: older files must not overwrite this one."""
        if self._reading is not None:
            self._archives.start_run(self._reading)
        self._replay.start()

    def commit(self, *, success: bool) -> None:
        """Archive the files of the last read; a failed run keeps them.

        Only a processed file is remembered: a refused one is read again once its cause is
        fixed. The file a replay recovered is archived already, and remembered from now on.
        """
        if not success:
            self._replay.forget()
            return
        self._replay.commit()
        if self._reading is not None:
            self._archives.complete(self._reading)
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
        refusal = self._format.refusal(data)
        self._taken.append(_Taken(name, _archive(refusal), digest))
        return _Chosen(name, data, digest, refusal)

    def _refuse_unread(self, file: RemoteFile) -> RejectedItem:
        """Refuse a file over the size cap; its content is not read."""
        bare = file.name.rpartition("/")[2]
        digest = unread_digest(bare, file.size)
        self._taken.append(_Taken(file.name, "failed", digest))
        return RejectedItem(f"{bare}@{digest[:DIGEST_CHARS]}:0", TOO_LARGE)

    def _items(self, chosen: _Chosen) -> Iterator[SourceItem | RejectedItem]:
        prefix = f"{chosen.name.rpartition('/')[2]}@{chosen.digest[:DIGEST_CHARS]}"
        if chosen.refusal is not None:
            yield RejectedItem(f"{prefix}:0", chosen.refusal)
            return
        for row in self._format.rows(chosen.data):
            yield row_item(f"{prefix}:{row.line}", row)


def _archive(refusal: str | None) -> ArchiveFolder:
    return "processed" if refusal is None else "failed"
