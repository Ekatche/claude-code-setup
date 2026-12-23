import pytest

from kit.errors import RowRejected, TransportError
from kit.transports.csv_reader import ParsedRow, read_csv

LATIN_1 = "code;name\r\n007;Société Générale\r\n".encode("latin-1")


def _read(data: bytes, *, encoding: str = "utf-8") -> list[ParsedRow]:
    return list(read_csv(data, encoding=encoding, delimiter=";"))


def test_latin_1_file_decodes_with_accents_and_leading_zeros() -> None:
    assert _read(LATIN_1, encoding="latin-1") == [
        ParsedRow(2, {"code": "007", "name": "Société Générale"})
    ]


def test_wrong_encoding_is_refused() -> None:
    with pytest.raises(TransportError, match="undecodable_file") as caught:
        _read(LATIN_1)
    assert caught.value.__cause__ is None


def test_utf_8_bom_is_stripped_from_the_first_header() -> None:
    assert _read(b"\xef\xbb\xbfcode;name\n1;a\n")[0].values == {"code": "1", "name": "a"}


def test_line_numbers_count_blank_lines_and_quoted_newlines() -> None:
    rows = _read(b'\ncode;name\n\n1;"a\nb;""c"""\n\n2;d\n')

    assert [(row.line, row.values["name"]) for row in rows] == [(4, 'a\nb;"c"'), (7, "d")]


def test_empty_and_missing_cells_become_none() -> None:
    rows = _read(b"a;b;c\n1;;\n2\n")

    assert [row.values for row in rows] == [
        {"a": "1", "b": None, "c": None},
        {"a": "2", "b": None, "c": None},
    ]


def test_too_many_cells_rejects_the_row_without_its_content() -> None:
    rows = read_csv(b"a;b\n1;2\nsecret;x;y\n", encoding="utf-8", delimiter=";")
    assert next(rows).line == 2

    with pytest.raises(RowRejected) as caught:
        next(rows)

    assert caught.value.reason == "malformed_row"
    assert caught.value.detail == "line 3: 3 cells for 2 columns"


@pytest.mark.parametrize("data", [b"", b"\n\n"])
def test_a_header_row_is_required(data: bytes) -> None:
    with pytest.raises(TransportError, match="missing_header"):
        _read(data)


def test_duplicate_columns_are_refused() -> None:
    with pytest.raises(TransportError, match="duplicate_header"):
        _read(b"a;a\n1;2\n")


def test_a_truncated_quoted_cell_is_refused() -> None:
    with pytest.raises(TransportError, match="malformed_csv: line 2"):
        _read(b'a;b\n1;"cut')
