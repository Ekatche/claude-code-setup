"""Find the archived files of a flow, and tell which ones hold older values than another."""

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

from kit.runner.adapters.csv_format import TOO_LARGE, CsvFormat, unread_digest
from kit.state.port import StateStore
from kit.transports.files import (
    MAX_FILE_BYTES,
    FileTransport,
    RemoteFile,
    archive_time,
    split_pattern,
)

# Orders the exports: time of the archive, then what orders the runs, for a same second.
type Age = tuple[str, datetime, str]


@dataclass(frozen=True)
class FoundFile:
    """The file behind a ref.

    Attributes:
        name: Its name in the archives or the inbox.
        data: Its content, empty when it is too large to be read.
        refusal: Why it is refused as a whole, `None` when it can be read.
        age: Place of the file among the exports of the flow.
        archived: Whether it left the inbox.
        seen: Whether a run or a replay processed its content.
        outdated: Whether another content of the flow was processed since.
    """

    name: str
    data: bytes
    refusal: str | None
    age: Age
    archived: bool
    seen: bool
    outdated: bool

    @property
    def processed(self) -> bool:
        """Whether its records were all handled once, so that a row may be read alone."""
        return self.seen or self.name.startswith("processed/")


class CsvArchives:
    """Read the archives of one flow, and remember the refused files a replay recovered.

    A recovered file stays in `failed/`, where its name still tells how old its values are.
    The state store remembers its content, as for any processed file, and its archive name.
    """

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

    def find(self, file: str, digest: str) -> FoundFile | None:
        """Look for a file by its name in the inbox and the start of its digest.

        Of several copies, the one that was processed first tells the age of the values: the
        later ones were archived without being read.
        """
        for listed in self._candidates(file):
            if listed.size > MAX_FILE_BYTES:
                if unread_digest(file, listed.size).startswith(digest):
                    return self._found(listed, b"", TOO_LARGE)
                continue
            data = self._transport.read(listed.name)
            if hashlib.sha256(data).hexdigest().startswith(digest):
                return self._found(listed, data, self._format.refusal(data))
        return None

    def remember(self, found: FoundFile) -> None:
        """Count a refused file as processed, now that a replay handled all its records."""
        # The content last: a file that is only half remembered is recovered again.
        for digest in (_mark(found.name), hashlib.sha256(found.data).hexdigest()):
            self._state.remember_file(self._flow_id, digest, found.name)

    def _candidates(self, file: str) -> Iterator[RemoteFile]:
        """Give the files that may be the one of a ref: processed, refused, then waiting."""
        failed = self._named("failed", file)
        recovered = [item for item in failed if self._recovered(item)]
        yield from sorted([*self._named("processed", file), *recovered], key=_age)
        yield from sorted((item for item in failed if item not in recovered), key=_age)
        yield from self._named(self._inbox, file)

    def _named(self, folder: str, file: str) -> list[RemoteFile]:
        """List the files of a folder with this name, which an archive prefixes."""
        listed = self._transport.list(f"{folder}/*" if folder else "*")
        bare = ((item, item.name.rpartition("/")[2]) for item in listed)
        return [item for item, name in bare if name == file or name.endswith(f"_{file}")]

    def _found(self, listed: RemoteFile, data: bytes, refusal: str | None) -> FoundFile:
        digest = hashlib.sha256(data).hexdigest()
        return FoundFile(
            name=listed.name,
            data=data,
            refusal=refusal,
            age=_age(listed),
            archived=listed.name.startswith(("processed/", "failed/")),
            seen=refusal is None and self._state.seen_file(self._flow_id, digest),
            outdated=refusal is None and self._outdated(listed, digest),
        )

    def _outdated(self, file: RemoteFile, digest: str) -> bool:
        """Tell whether another content was processed since this file was archived.

        Archive times have a one-second resolution. A file taken by a run in the same second
        counts as since; between two refused files, the modification date decides.
        """
        time = _age(file)[0]
        for other in self._transport.list(f"processed/*Z_{self._glob}"):
            if _age(other)[0] >= time and not self._is_copy(other, file, digest):
                return True
        return any(
            _age(other) > _age(file) and self._recovered(other)
            for other in self._transport.list(f"failed/*Z_{self._glob}")
        )

    def _is_copy(self, other: RemoteFile, file: RemoteFile, digest: str) -> bool:
        """Tell whether a file is this one, or holds the same bytes under another name."""
        if other.name == file.name or other.size != file.size:
            return other.name == file.name
        return hashlib.sha256(self._transport.read(other.name)).hexdigest() == digest

    def _recovered(self, archive: RemoteFile) -> bool:
        return self._state.seen_file(self._flow_id, _mark(archive.name))


def _age(file: RemoteFile) -> Age:
    return archive_time(file.name) or "", file.modified_at, file.name


def _mark(archive: str) -> str:
    """Identify a recovered archive by its name, which no other archive takes."""
    return hashlib.sha256(f"recovered:{archive}".encode()).hexdigest()
