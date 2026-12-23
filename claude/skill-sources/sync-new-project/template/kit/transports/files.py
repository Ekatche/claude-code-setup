"""File transport port and the rules every adapter shares.

A transport works on the files of one root folder. Names are plain file names: anything that
could point elsewhere is refused.
"""

import builtins
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from io import BytesIO
from typing import Literal, Protocol

from kit.errors import TransportError

MAX_FILE_BYTES = 50 * 1024 * 1024
_CHUNK_BYTES = 1024 * 1024
_PARTIAL_SUFFIXES = (".tmp", ".part")

ArchiveFolder = Literal["processed", "failed"]


@dataclass(frozen=True, slots=True)
class RemoteFile:
    """A file seen by a transport; `modified_at` is timezone aware."""

    name: str
    size: int
    modified_at: datetime


class FileTransport(Protocol):
    """Access to the files of one root folder. Every failure is a `TransportError`."""

    def list(self, pattern: str) -> builtins.list[RemoteFile]:
        """Give the regular files matching a glob pattern, oldest first, then by name."""
        ...

    def read(self, name: str) -> bytes:
        """Give the content of a file of at most `MAX_FILE_BYTES`."""
        ...

    def write_atomic(self, name: str, data: bytes) -> None:
        """Write `<name>.tmp`, then rename it. An existing `name` is never overwritten."""
        ...

    def move(self, name: str, folder: ArchiveFolder) -> str:
        """Archive a file and give its archived name. An existing archive is never overwritten."""
        ...


def check_name(name: str) -> str:
    """Return the name if it designates a file of the root folder itself."""
    if name in ("", ".", "..") or any(character in name for character in "/\\\0"):
        raise TransportError("invalid_name")
    return name


def matching(files: Iterable[RemoteFile], pattern: str) -> list[RemoteFile]:
    """Keep the files matching the pattern, sorted by modification date then name."""
    kept = (item for item in files if fnmatchcase(item.name, pattern))
    return sorted(kept, key=lambda item: (item.modified_at, item.name))


def ready_files(
    files: list[RemoteFile], *, now: datetime, min_age_seconds: int
) -> list[RemoteFile]:
    """Keep the files that are safe to read.

    Args:
        files: Listing of a transport.
        now: Current time, timezone aware.
        min_age_seconds: Age under which a file may still be being uploaded.

    Returns:
        The files that are neither partial uploads by their name nor too recent.
    """
    newest = now - timedelta(seconds=min_age_seconds)
    return [
        item
        for item in files
        if not item.name.lower().endswith(_PARTIAL_SUFFIXES) and item.modified_at <= newest
    ]


def archive_name(name: str) -> str:
    """Prefix a name with the current UTC time."""
    return f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}_{name}"


def check_size(size: int) -> None:
    """Refuse a file over the size cap."""
    if size > MAX_FILE_BYTES:
        raise TransportError("file_too_large")


def read_capped(read: Callable[[int], bytes]) -> bytes:
    """Read a stream to its end, never asking for more than one byte over the size cap.

    The announced size of a file cannot be trusted, so the cap also applies here.
    """
    content = BytesIO()
    while chunk := read(min(_CHUNK_BYTES, MAX_FILE_BYTES + 1 - content.tell())):
        content.write(chunk)
        check_size(content.tell())
    return content.getvalue()
