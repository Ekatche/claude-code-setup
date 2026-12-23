"""File transport port and the rules every adapter shares.

A transport works on the files of one root folder. A name is `[<folder>/]<file>` relative to
that root: anything that could point elsewhere is refused.
"""

import builtins
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from io import BytesIO
from typing import Literal, Protocol, get_args

from kit.errors import TransportError
from kit.observability.log import get_logger

MAX_FILE_BYTES = 50 * 1024 * 1024
_CHUNK_BYTES = 1024 * 1024
_PARTIAL_SUFFIXES = (".tmp", ".part")

ArchiveFolder = Literal["processed", "failed"]
_ARCHIVED = re.compile(r"(?:processed|failed)/(\d{8}T\d{6}Z)_")  # see `archive_name`

_logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RemoteFile:
    """A file seen by a transport; `modified_at` is timezone aware."""

    name: str
    size: int
    modified_at: datetime


class FileTransport(Protocol):
    """Access to the files of one root folder. Every failure is a `TransportError`."""

    def list(self, pattern: str) -> builtins.list[RemoteFile]:
        """Give the regular files matching a pattern, oldest first, then by name.

        The pattern is `[<folder>/]<file glob>`; the names returned keep the folder. A folder
        that does not exist gives an empty list: an inbox not created yet is not an error.
        """
        ...

    def read(self, name: str) -> bytes:
        """Give the content of a file of at most `MAX_FILE_BYTES`."""
        ...

    def write_atomic(self, name: str, data: bytes) -> None:
        """Write `<name>.tmp`, then rename it. An existing `name` is never overwritten.

        The folder of the name must exist: a missing outbox is not created.
        """
        ...

    def move(self, name: str, folder: ArchiveFolder) -> str:
        """Archive a file into `<root>/<folder>/` and give its name there.

        An existing archive is never overwritten, and an archived file cannot be moved again.
        """
        ...


def _is_plain(segment: str) -> bool:
    return segment not in ("", ".", "..") and not any(c in segment for c in "/\\\0")


def _split(path: str, error: str) -> tuple[str, str]:
    """Split `[<folder>/]<file>`; the folder of a file of the root is the empty string."""
    segments = path.split("/")
    if len(segments) > 2 or not all(_is_plain(segment) for segment in segments):
        raise TransportError(error)
    return "/".join(segments[:-1]), segments[-1]


def split_name(name: str) -> tuple[str, str]:
    """Check a file name and give its folder and file parts."""
    return _split(name, "invalid_name")


def split_pattern(pattern: str) -> tuple[str, str]:
    """Check a listing pattern and give its folder, without wildcards, and its file glob."""
    folder, file_pattern = _split(pattern, "invalid_pattern")
    if any(wildcard in folder for wildcard in "*?["):
        raise TransportError("invalid_pattern")
    return folder, file_pattern


def split_movable(name: str) -> tuple[str, str]:
    """Check the name of a file to archive: it must not be in an archive folder already."""
    folder, file = split_name(name)
    # Case is ignored: some filesystems do not tell `Processed` from `processed`.
    if folder.casefold() in get_args(ArchiveFolder):
        raise TransportError("already_archived")
    return folder, file


def listing(files: Iterable[RemoteFile], folder: str, file_pattern: str) -> list[RemoteFile]:
    """Turn the files of one folder into the result of `list`.

    Args:
        files: Regular files of the folder, under their bare names.
        folder: Folder of the pattern, empty for the root.
        file_pattern: Glob the bare names must match.

    Returns:
        The matching files whose name `read` accepts, named with their folder, sorted by
        modification date then name. The others are only counted in the log.
    """
    matched = [item for item in files if fnmatchcase(item.name, file_pattern)]
    readable = [item for item in matched if _is_plain(item.name)]
    if skipped := len(matched) - len(readable):
        _logger.warning("unreadable_names_skipped", extra={"fields": {"count": skipped}})
    if folder:
        readable = [replace(item, name=f"{folder}/{item.name}") for item in readable]
    return sorted(readable, key=lambda item: (item.modified_at, item.name))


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


def processed_since(transport: FileTransport, name: str, file_glob: str) -> bool:
    """Tell whether a file matching the glob was processed since `name` was archived.

    Archive times have a one-second resolution: the same second counts as since. A `name`
    that is not an archive has no archive time, and nothing is since it.
    """
    archived = _ARCHIVED.match(name)
    if archived is None:
        return False
    others = transport.list(f"processed/*Z_{file_glob}")
    stamps = (_ARCHIVED.match(other.name) for other in others)
    return any(stamp is not None and stamp[1] >= archived[1] for stamp in stamps)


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
