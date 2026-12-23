import pytest

from kit.errors import TransportError
from kit.transports.csv_reader import ParsedRow, RejectedRow, read_csv

LATIN_1 = "code;name\r\n007;Société Générale\r\n".encode("latin-1")


def _read(data: bytes, *, encoding: str = "utf-8") -> list[ParsedRow | RejectedRow]:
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
    assert _read(b"\xef\xbb\xbfcode;name\n1;a\n") == [ParsedRow(2, {"code": "1", "name": "a"})]


def test_line_numbers_count_blank_lines_and_quoted_newlines() -> None:
    assert _read(b'\ncode;name\n\n1;"a\nb;""c"""\n\n2;d\n') == [
        ParsedRow(4, {"code": "1", "name": 'a\nb;"c"'}),
        ParsedRow(7, {"code": "2", "name": "d"}),
    ]


def test_empty_cells_become_none() -> None:
    assert _read(b"a;b;c\n1;;\n") == [ParsedRow(2, {"a": "1", "b": None, "c": None})]


@pytest.mark.parametrize("bad_line", [b"secret;x;y", b"secret"])
def test_a_wrong_cell_count_rejects_the_row_and_reading_goes_on(bad_line: bytes) -> None:
    assert _read(b"a;b\n1;2\n" + bad_line + b"\n3;4\n") == [
        ParsedRow(2, {"a": "1", "b": "2"}),
        RejectedRow(3, "malformed_row"),
        ParsedRow(4, {"a": "3", "b": "4"}),
    ]


def test_a_last_line_cut_mid_row_is_rejected_not_padded() -> None:
    assert _read(b"a;b;c\r\n1;2;3\r\n4;5")[-1] == RejectedRow(3, "malformed_row")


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
