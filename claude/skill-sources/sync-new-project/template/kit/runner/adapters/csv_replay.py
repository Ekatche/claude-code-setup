"""Read again the records behind the dead letters of a file source."""

import hashlib
import re
from collections.abc import Iterator, Sequence

from kit.runner.adapters.csv_format import TOO_LARGE, CsvFormat, row_item, unread_digest
from kit.runner.ports import RejectedItem, SourceItem
from kit.state.port import StateStore
from kit.transports.files import (
    MAX_FILE_BYTES,
    FileTransport,
    RemoteFile,
    processed_since,
    split_pattern,
)

_REF = re.compile(r"(?P<file>.+)@(?P<digest>[0-9a-f]{12}):(?P<line>\d+)", re.DOTALL)
_SUPERSEDED = "newer_file_processed"


class CsvReplay:
    """Find the files behind refs, in the archives or the inbox, and give their records."""

    def __init__(
        self,
        transport: FileTransport,
        csv_format: CsvFormat,
        state: StateStore,
        *,
        flow_id: str,
        pattern: str,
    ) -> None:
        """Keep where the files of the flow are and how they are read."""
        self._transport = transport
        self._format = csv_format
        self._state = state
        self._flow_id = flow_id
        self._inbox, self._glob = split_pattern(pattern)

    def batch(self, refs: Sequence[str]) -> list[str]:
        """See `RecordSource.replay_batch`.

        The keys of two exports must never meet in one batch: a whole file that gives records
        is read alone. One that gives none lets the row refs be read, so that it never starves
        them; later whole files wait in both cases.
        """
        whole = [ref for ref in refs if (match := _REF.fullmatch(ref)) and match["line"] == "0"]
        if not whole:
            return list(refs)
        first = whole[0]
        if any(item.ref != first for item in self.read([first])):
            return [first]
        later = set(whole[1:])
        return [ref for ref in refs if ref not in later]

    def read(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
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
            f"{prefix}:{row.line}": row_item(f"{prefix}:{row.line}", row)
            for row in self._format.rows(data)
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
        if processed_since(self._transport, archived, self._glob):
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
            unread = unread_digest(file, listed.size)
            return (b"", TOO_LARGE) if unread.startswith(digest) else None
        data = self._transport.read(listed.name)
        if not hashlib.sha256(data).hexdigest().startswith(digest):
            return None
        return data, self._format.refusal(data)
