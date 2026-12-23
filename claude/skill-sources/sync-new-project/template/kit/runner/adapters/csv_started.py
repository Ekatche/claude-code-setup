"""Remember which files a run or a replay started to write, and which of them completed."""

import hashlib
from collections.abc import Callable, Iterable, Iterator
from itertools import count

from kit.state.port import StateStore


class StartedFiles:
    """Marks of the files that were started, kept in the state store.

    A started file can leave the inbox without a trace, and the store cannot list what it
    remembers. So a start is noted on an archive: the newest one that is older than the values
    written. The starts of one archive are numbered, each with the content that was started.
    """

    def __init__(self, state: StateStore, flow_id: str) -> None:
        """Keep where the marks are stored."""
        self._state = state
        self._flow_id = flow_id
        # Archive of the start of each content; `None` when it may have others, not known here.
        self._begun: dict[str, str | None] = {}

    def start(self, digest: str, archive: str) -> None:
        """Note that the values of a content are about to be written, after those of an archive.

        "started" comes last: a start that is only half remembered counts for nothing, and
        another content never takes its number. Nothing is written before it is remembered.
        """
        begun = _mark("begun", digest)
        again = self._state.seen_file(self._flow_id, begun)
        self._begun[digest] = None if again else archive
        self._state.remember_file(self._flow_id, begun, archive)
        number = next(
            number
            for number in count(1)
            if not self._marked("taken", number, archive)
            or (
                self._marked(digest, number, archive)
                and not self._marked("completed", number, archive)
            )
        )
        for what in ("taken", digest, "started"):
            self._state.remember_file(self._flow_id, _mark(what, number, archive), archive)

    def complete(self, digest: str, archives: Callable[[], Iterable[str]]) -> None:
        """Note that every record of a content is settled, wherever it was started.

        Args:
            digest: Content that was read.
            archives: Lists the archives; called only when the content was started before.
        """
        if digest not in self._begun:
            return
        archive = self._begun.pop(digest)
        for name in archives() if archive is None else [archive]:
            for number in self._numbers(name):
                if self._marked(digest, number, name):
                    done = _mark("completed", number, name)
                    self._state.remember_file(self._flow_id, done, name)

    def overtaken(self, archive: str, digest: str) -> bool:
        """Tell whether another content than this one was started after an archive."""
        return any(
            self._marked("started", number, archive) and not self._marked(digest, number, archive)
            for number in self._numbers(archive)
        )

    def unfinished(self, archive: str) -> list[int]:
        """Give the numbers of the starts of an archive that did not complete."""
        return [
            number
            for number in self._numbers(archive)
            if not self._marked("completed", number, archive)
            and self._marked("started", number, archive)
        ]

    def is_start_of(self, digest: str, number: int, archive: str) -> bool:
        """Tell whether a start is the one of this content."""
        return self._marked(digest, number, archive)

    def _numbers(self, archive: str) -> Iterator[int]:
        """Give the numbers taken by the starts of an archive."""
        for number in count(1):
            if not self._marked("taken", number, archive):
                return
            yield number

    def _marked(self, what: str, number: int, archive: str) -> bool:
        return self._state.seen_file(self._flow_id, _mark(what, number, archive))


def _mark(*parts: str | int) -> str:
    """Identify a mark; an archive name comes last, and no other archive takes it."""
    return hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()
