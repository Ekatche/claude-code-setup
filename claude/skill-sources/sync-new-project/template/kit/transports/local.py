"""File transport over a local folder.

Symbolic links inside the folder are not followed. Folders are opened once and files are then
reached from that descriptor, so swapping a folder during an operation redirects nothing.
"""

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
    check_size,
    listing,
    read_capped,
    split_movable,
    split_name,
    split_pattern,
)

_logger = get_logger(__name__)


@contextmanager
def _io_errors() -> Iterator[None]:
    """Turn a system error into a `TransportError` that holds no path."""
    try:
        yield
    except OSError as error:
        raise TransportError(f"io_error: {type(error).__name__}") from None


@contextmanager
def _descriptor(path: str | Path, flags: int, dir_fd: int | None = None) -> Iterator[int]:
    descriptor = os.open(path, flags, dir_fd=dir_fd)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def _folder(root: int, folder: str, refusal: str = "folder_invalid") -> Iterator[int]:
    """Yield a descriptor on the root, or on one of its folders if it is a real folder."""
    if not folder:
        yield root
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        descriptor = os.open(folder, flags, dir_fd=root)
    except OSError as error:
        if error.errno in (errno.ENOTDIR, errno.ELOOP):  # a link or a file
            raise TransportError(refusal) from None
        raise
    try:
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def _regular_file(folder: int, file: str) -> Iterator[int]:
    """Yield a read descriptor on a regular file, checked on the descriptor itself."""
    # `O_NONBLOCK` so that opening a pipe does not wait for a writer.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(file, flags, dir_fd=folder)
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


def _exists(folder: int, file: str) -> bool:
    try:
        os.stat(file, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _scan(folder: int) -> Iterator[RemoteFile]:
    with os.scandir(folder) as entries:
        for entry in entries:
            # A file renamed or removed while listing is not part of the listing.
            with suppress(FileNotFoundError):
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    modified_at = datetime.fromtimestamp(info.st_mtime, UTC)
                    yield RemoteFile(entry.name, info.st_size, modified_at)


def _write_new(folder: int, file: str, data: bytes) -> None:
    """Create a file that must not exist yet, not even as a link, and make it durable."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(file, flags, 0o666, dir_fd=folder), "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _remove_tmp(folder: int, temporary: str) -> None:
    """Remove a partial file, without masking the error that led here."""
    try:
        os.unlink(temporary, dir_fd=folder)
    except FileNotFoundError:
        return
    except OSError as error:
        fields = {"file": temporary, "error_type": type(error).__name__}
        _logger.warning("tmp_cleanup_failed", extra={"fields": fields})


class LocalFileTransport:
    """`FileTransport` over the files of a local folder."""

    def __init__(self, root: Path) -> None:
        """Work in `root`; archive folders are created inside it when needed."""
        self._root = root

    def list(self, pattern: str) -> builtins.list[RemoteFile]:
        """Give the regular files matching a pattern, oldest first, then by name."""
        folder, file_pattern = split_pattern(pattern)
        with _io_errors(), self._opened_root() as root:
            try:
                with _folder(root, folder) as directory:
                    return listing(_scan(directory), folder, file_pattern)
            except FileNotFoundError:
                return []

    def read(self, name: str) -> bytes:
        """Give the content of a file of at most `MAX_FILE_BYTES`."""
        folder, file = split_name(name)
        with (
            _io_errors(),
            self._opened_root() as root,
            _folder(root, folder) as directory,
            _regular_file(directory, file) as descriptor,
        ):
            check_size(os.fstat(descriptor).st_size)
            return read_capped(partial(os.read, descriptor))

    def write_atomic(self, name: str, data: bytes) -> None:
        """Write `<name>.tmp`, then rename it. An existing `name` is never overwritten."""
        folder, file = split_name(name)
        temporary = f"{file}.tmp"
        with _io_errors(), self._opened_root() as root, _folder(root, folder) as directory:
            if _exists(directory, file):
                raise TransportError("target_exists")
            with suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=directory)
            try:
                _write_new(directory, temporary, data)
                os.rename(temporary, file, src_dir_fd=directory, dst_dir_fd=directory)
            except BaseException:
                _remove_tmp(directory, temporary)
                raise
        _logger.info("file_written", extra={"fields": {"file": name, "size": len(data)}})

    def move(self, name: str, folder: ArchiveFolder) -> str:
        """Archive a file into `<root>/<folder>/` and give its name there."""
        source_folder, file = split_movable(name)
        archived = archive_name(file)
        with _io_errors(), self._opened_root() as root, _folder(root, source_folder) as source:
            if not stat.S_ISREG(os.stat(file, dir_fd=source, follow_symlinks=False).st_mode):
                raise TransportError("not_a_file")
            with suppress(FileExistsError):
                os.mkdir(folder, dir_fd=root)
            with _folder(root, folder, "archive_folder_invalid") as target:
                if _exists(target, archived):
                    raise TransportError("archive_name_taken")
                os.rename(file, archived, src_dir_fd=source, dst_dir_fd=target)
        fields = {"file": name, "folder": folder, "archived": archived}
        _logger.info("file_archived", extra={"fields": fields})
        return f"{folder}/{archived}"

    @contextmanager
    def _opened_root(self) -> Iterator[int]:
        # The root comes from the configuration: it may itself be a link.
        with _descriptor(self._root, os.O_RDONLY | os.O_DIRECTORY) as root:
            yield root
