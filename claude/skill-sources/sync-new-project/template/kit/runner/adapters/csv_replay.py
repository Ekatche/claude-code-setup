"""Read again the records behind the dead letters of a file source."""

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace

from kit.runner.adapters.csv_archives import CsvArchives, FoundFile
from kit.runner.adapters.csv_format import CsvFormat, row_item
from kit.runner.ports import OUTDATED, RejectedItem, SourceItem

_REF = re.compile(r"(?P<file>.+)@(?P<digest>[0-9a-f]{12}):(?P<line>\d+)", re.DOTALL)

# File name and digest of a ref.
type _File = tuple[str, str]


@dataclass(frozen=True)
class _Ref:
    """A ref and its parts; line 0 is the whole file."""

    text: str
    file: _File
    line: int


@dataclass(frozen=True)
class _Loaded:
    """A file that was read, with the items of the lines asked for: all of them for line 0."""

    found: FoundFile
    items: Mapping[int, SourceItem | RejectedItem]

    @property
    def gives_records(self) -> bool:
        """Whether the ref of the whole file stands for its records."""
        found = self.found
        return found.refusal is None and not found.seen and not found.outdated


class CsvReplay:
    """Choose what one replay reads, and give its records.

    A file is read once: `batch` keeps what it read for the `read` that follows.
    """

    def __init__(self, archives: CsvArchives, csv_format: CsvFormat) -> None:
        """Keep where the files are and how they are read."""
        self._archives = archives
        self._format = csv_format
        self._files: dict[_File, _Loaded | None] = {}
        self._recovered: list[FoundFile] = []

    def batch(self, refs: Sequence[str]) -> list[str]:
        """See `RecordSource.replay_batch`.

        The keys of two exports must never meet in one batch: a whole file that gives records
        is read with the other refs of that file only. One that gives none lets the row refs
        be read, so that it never starves them; later whole files wait in both cases.

        A file still in the inbox is left to the next run. The rows of a file that was never
        processed wait for it: written alone, an older file could still overwrite them.
        """
        self.forget()
        parsed = _parse(refs)
        whole = self._first_whole(parsed)
        if whole is not None and self._gives_records(whole):
            chosen = [ref for ref in parsed if ref.file == whole.file]
        else:
            rows = [ref for ref in parsed if ref.line > 0]
            self._load(rows)
            chosen = [ref for ref in rows if self._may_be_read_alone(ref)]
            chosen += [] if whole is None else [whole]
        unknown = set(refs) - {ref.text for ref in parsed}
        return [*sorted(unknown), *(ref.text for ref in sorted(chosen, key=self._order))]

    def read(self, refs: Sequence[str]) -> Iterator[SourceItem | RejectedItem]:
        """See `RecordSource.read_refs`.

        A `:0` ref gives the current refusal of its file. Once the file is readable it gives
        every record of the file, each under its own ref; but nothing when the same content
        was processed since, and `newer_file_processed` when another file was: its values
        would overwrite newer ones.
        """
        parsed = {ref.text: ref for ref in _parse(refs)}
        self._load(parsed.values())
        given: set[str] = set()
        for text in refs:
            for item in self._items(text, parsed.get(text)):
                if item.ref not in given:
                    given.add(item.ref)
                    yield item
        self._files = {}

    def start(self) -> None:
        """Count the files whose records were given as newer, before their first write."""
        for found in self._recovered:
            self._archives.start_recovery(found)

    def commit(self) -> None:
        """Count the files whose records were all given, and handled since, as processed."""
        for found in self._recovered:
            self._archives.remember(found)
        self.forget()

    def forget(self) -> None:
        """Drop what the last replay read: it did not succeed, or is over."""
        self._files = {}
        self._recovered = []
        self._archives.forget()

    def _load(self, refs: Iterable[_Ref]) -> None:
        """Read the files of these refs that are not read yet, one after the other."""
        wanted: dict[_File, set[int]] = {}
        for ref in refs:
            if ref.file not in self._files:
                wanted.setdefault(ref.file, set()).add(ref.line)
        for file, lines in wanted.items():
            found = self._archives.find(*file)
            self._files[file] = None if found is None else self._loaded(found, file, lines)

    def _loaded(self, found: FoundFile, file: _File, lines: set[int]) -> _Loaded:
        """Keep the wanted rows of a file rather than its content, unless it is recovered."""
        if found.refusal is not None:
            return _Loaded(found, {})
        prefix = "@".join(file)
        items = {
            row.line: row_item(f"{prefix}:{row.line}", row)
            for row in self._format.rows(found.data)
            if 0 in lines or row.line in lines
        }
        return _Loaded(found if 0 in lines else replace(found, data=b""), items)

    def _first_whole(self, refs: Sequence[_Ref]) -> _Ref | None:
        """Give the oldest whole-file ref, leaving out the files a run will read anyway."""
        oldest: _Ref | None = None
        for ref in refs:
            if ref.line > 0:
                continue
            self._load([ref])
            loaded = self._files[ref.file]
            if loaded is not None and not (loaded.found.archived or loaded.found.seen):
                self._drop_rows(ref)
            elif oldest is None or self._order(ref) < self._order(oldest):
                if oldest is not None:
                    self._drop_rows(oldest)
                oldest = ref
            else:
                self._drop_rows(ref)
        return oldest

    def _drop_rows(self, ref: _Ref) -> None:
        """Free the content of a file that waits; its rows wait with it, so none is read."""
        loaded = self._files[ref.file]
        if loaded is not None and not loaded.found.processed:
            self._files[ref.file] = _Loaded(replace(loaded.found, data=b""), {})

    def _gives_records(self, ref: _Ref) -> bool:
        loaded = self._files[ref.file]
        return loaded is not None and loaded.gives_records

    def _may_be_read_alone(self, ref: _Ref) -> bool:
        """Tell whether a row does not depend on its file; one that is gone does not."""
        loaded = self._files[ref.file]
        return loaded is None or loaded.found.processed

    def _order(self, ref: _Ref) -> tuple[object, ...]:
        """Sort by export, oldest first, then by line; what is gone comes first."""
        loaded = self._files[ref.file]
        return (False,) if loaded is None else (True, loaded.found.age, ref.line)

    def _items(self, text: str, ref: _Ref | None) -> list[SourceItem | RejectedItem]:
        """Give what one ref stands for."""
        loaded = None if ref is None else self._files[ref.file]
        if ref is None or loaded is None:
            return [RejectedItem(text, "source_gone")]
        found = loaded.found
        if found.refusal is not None:
            return [RejectedItem(text, found.refusal)]
        if ref.line > 0:
            item = loaded.items.get(ref.line, RejectedItem(text, "source_gone"))
            if isinstance(item, SourceItem):
                item = replace(item, outdated=found.outdated, unfinished=found.unfinished)
            return [item]
        if found.seen:
            return []
        if found.outdated:
            return [RejectedItem(text, OUTDATED)]
        self._recovered.append(found)
        return list(loaded.items.values())


def _parse(refs: Iterable[str]) -> list[_Ref]:
    """Split the refs, leaving out what is not one."""
    matches = [(ref, _REF.fullmatch(ref)) for ref in refs]
    return [
        _Ref(ref, (match["file"], match["digest"]), int(match["line"]))
        for ref, match in matches
        if match is not None
    ]
