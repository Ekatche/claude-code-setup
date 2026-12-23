"""File transport over a local folder. Symbolic links inside the folder are not followed."""

import builtins
import errno
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from kit.errors import TransportError
from kit.observability.log import get_logger
from kit.transports.files import (
    ArchiveFolder,
    RemoteFile,
    archive_name,
    check_name,
    check_size,
    matching,
    read_capped,
)

_logger = get_logger(__name__)


@contextmanager
def _io_errors() -> Iterator[None]:
    """Turn a system error into a `TransportError` that holds no path."""
    try:
        yield
    except OSError as error:
        raise TransportError(f"io_error: {type(error).__name__}") from None


def _scan(root: Path) -> Iterator[RemoteFile]:
    with os.scandir(root) as entries:
        for entry in entries:
            # A file renamed or removed while listing is not part of the listing.
            with suppress(FileNotFoundError):
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    modified_at = datetime.fromtimestamp(info.st_mtime, UTC)
                    yield RemoteFile(entry.name, info.st_size, modified_at)


@contextmanager
def _open_regular(path: Path) -> Iterator[int]:
    """Yield a read descriptor on a regular file, checked on the descriptor itself."""
    try:
        # `O_NONBLOCK` so that opening a pipe does not wait for a writer.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        if error.errno == errno.ELOOP:  # a symbolic link
            raise TransportError("not_a_file") from None
        raise
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise TransportError("not_a_file")
        yield descriptor
    finally:
        os.close(descriptor)


def _ensure_folder(folder: Path) -> None:
    """Create an archive folder, refusing a link or anything else under its name."""
    with suppress(FileExistsError):
        folder.mkdir()
    if not stat.S_ISDIR(folder.lstat().st_mode):
        raise TransportError("archive_folder_invalid")


def _remove_tmp(temporary: Path) -> None:
    """Remove a partial file, without masking the error that led here."""
    try:
        temporary.unlink(missing_ok=True)
    except OSError as error:
        fields = {"file": temporary.name, "error_type": type(error).__name__}
        _logger.warning("tmp_cleanup_failed", extra={"fields": fields})


class LocalFileTransport:
    """`FileTransport` over the files of a local folder."""

    def __init__(self, root: Path) -> None:
        """Work in `root`; archive folders are created inside it when needed."""
        self._root = root

    def list(self, pattern: str) -> builtins.list[RemoteFile]:
        """Give the regular files matching a glob pattern, oldest first, then by name."""
        with _io_errors():
            return matching(_scan(self._root), pattern)

    def read(self, name: str) -> bytes:
        """Give the content of a file of at most `MAX_FILE_BYTES`."""
        path = self._root / check_name(name)
        with _io_errors(), _open_regular(path) as descriptor:
            check_size(os.fstat(descriptor).st_size)
            return read_capped(partial(os.read, descriptor))

    def write_atomic(self, name: str, data: bytes) -> None:
        """Write `<name>.tmp`, then rename it. An existing `name` is never overwritten."""
        target = self._root / check_name(name)
        temporary = self._root / f"{name}.tmp"
        with _io_errors():
            if os.path.lexists(target):
                raise TransportError("target_exists")
            # Exclusive creation after removal: a link left under this name is not followed.
            temporary.unlink(missing_ok=True)
            try:
                with temporary.open("xb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.rename(temporary, target)
            except BaseException:
                _remove_tmp(temporary)
                raise
        _logger.info("file_written", extra={"fields": {"file": name, "size": len(data)}})

    def move(self, name: str, folder: ArchiveFolder) -> str:
        """Archive a file and give its archived name. An existing archive is never overwritten."""
        with _io_errors():
            source = self._existing_file(name)
            archived = archive_name(name)
            target = self._root / folder / archived
            _ensure_folder(target.parent)
            if os.path.lexists(target):
                raise TransportError("archive_name_taken")
            os.rename(source, target)
        fields = {"file": name, "folder": folder, "archived": archived}
        _logger.info("file_archived", extra={"fields": fields})
        return archived

    def _existing_file(self, name: str) -> Path:
        path = self._root / check_name(name)
        if not stat.S_ISREG(path.lstat().st_mode):
            raise TransportError("not_a_file")
        return path
