"""Tests of the transform registry and the mapping engine."""

from pathlib import Path
from typing import Any

import pytest

from kit.contracts.loader import load_mapping
from kit.contracts.models import FieldRule, MappingFile, SourceRow
from kit.errors import ContractError, RowRejected
from kit.mapping import transforms
from kit.mapping.engine import apply_mapping

MAPPINGS = Path(__file__).resolve().parents[2] / "mappings"
M1 = load_mapping(MAPPINGS / "acme-companies-to-hubspot.yaml")
M2 = load_mapping(MAPPINGS / "hubspot-deals-to-acme.yaml")

ROW: SourceRow = {
    "customer_code": "C001",
    "company_name": "  Acme  ",
    "country_code": "FR",
    "phone": "0102",
}


def _with_rule(mapping: MappingFile, index: int, **changes: Any) -> MappingFile:
    """Return a copy of a mapping with one field rule changed and validated again."""
    rules = list(mapping.fields)
    rules[index] = FieldRule.model_validate(rules[index].model_dump() | changes)
    return mapping.model_copy(update={"fields": tuple(rules)})


def test_erp_row_becomes_hubspot_values() -> None:
    record = apply_mapping(M1, ROW, "erp_to_hubspot")

    assert record.key == "C001"
    assert record.values == {
        "acme_customer_id": "C001",
        "name": "Acme",
        "country": "France",
        "phone": "0102",
    }
    assert record.if_empty == frozenset({"phone"})


def test_hubspot_record_becomes_erp_values() -> None:
    row = {"acme_order_id": "SO-1", "dealname": "Big deal", "amount": "1 234,50"}

    record = apply_mapping(M2, row, "hubspot_to_erp")

    assert record.key == "SO-1"
    assert record.values == {"order_number": "SO-1", "label": "Big deal", "total": "1234.5"}
    assert record.if_empty == frozenset()


def test_unmapped_value_rejects_the_row_without_leaking_it() -> None:
    with pytest.raises(RowRejected) as caught:
        apply_mapping(M1, {**ROW, "country_code": "ZZ"}, "erp_to_hubspot")

    assert caught.value.reason == "unmapped_value"
    assert caught.value.detail == "country"
    assert "ZZ" not in str(caught.value)


def test_skip_field_leaves_an_unmapped_field_out() -> None:
    mapping = _with_rule(M1, 1, on_unmapped="skip_field", write="if_empty")

    record = apply_mapping(mapping, {**ROW, "country_code": "ZZ"}, "erp_to_hubspot")

    assert "country" not in record.values
    assert record.if_empty == frozenset({"phone"})


def test_default_replaces_an_unmapped_value() -> None:
    mapping = _with_rule(M1, 1, on_unmapped="default", default="Other")

    record = apply_mapping(mapping, {**ROW, "country_code": "ZZ"}, "erp_to_hubspot")

    assert record.values["country"] == "Other"


def test_fields_owned_by_the_target_side_are_not_written() -> None:
    mapping = _with_rule(M1, 2, owner="hubspot", required=True)

    record = apply_mapping(mapping, {**ROW, "phone": None}, "erp_to_hubspot")

    assert "phone" not in record.values
    assert record.if_empty == frozenset()


@pytest.mark.parametrize("key", [None, "", "   "])
def test_missing_key_and_blank_key_are_rejected(key: str | None) -> None:
    with pytest.raises(RowRejected) as caught:
        apply_mapping(M1, {**ROW, "customer_code": key}, "erp_to_hubspot")

    assert caught.value.reason == "missing_key"


def test_absent_key_column_is_rejected() -> None:
    with pytest.raises(RowRejected) as caught:
        apply_mapping(M1, {"company_name": "Acme"}, "erp_to_hubspot")

    assert caught.value.reason == "missing_key"


@pytest.mark.parametrize("row", [{}, {"acme_order_id": None}, {"acme_order_id": "  "}])
def test_blank_key_is_allowed_when_the_target_assigns_it(row: SourceRow) -> None:
    record = apply_mapping(M2, row, "hubspot_to_erp")

    assert record.key is None
    assert record.values == {"order_number": None, "label": None, "total": None}


@pytest.mark.parametrize("write_back", [{"erp": "order_number"}, {"hubspot": "other_property"}])
def test_blank_key_is_rejected_unless_written_back_to_the_source_key(
    write_back: dict[str, str],
) -> None:
    mapping = MappingFile.model_validate(M2.model_dump() | {"write_back": write_back})

    with pytest.raises(RowRejected) as caught:
        apply_mapping(mapping, {"dealname": "Big deal"}, "hubspot_to_erp")

    assert caught.value.reason == "missing_key"


def _with_key_transforms(mapping: MappingFile, *names: str) -> MappingFile:
    """Return a copy of a mapping whose key runs the named transforms."""
    key = mapping.key.model_dump() | {"transforms": names}
    return MappingFile.model_validate(mapping.model_dump() | {"key": key})


def test_key_is_stripped_then_transformed_under_both_names() -> None:
    mapping = _with_key_transforms(M1, "upper")

    record = apply_mapping(mapping, {**ROW, "customer_code": " c001 "}, "erp_to_hubspot")

    assert record.key == "C001"
    assert record.values["acme_customer_id"] == "C001"


def test_key_is_stripped_without_any_transform() -> None:
    record = apply_mapping(M1, {**ROW, "customer_code": " c001 "}, "erp_to_hubspot")

    assert record.key == "c001"


def test_key_transforms_run_in_order_on_the_stripped_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transforms, "_REGISTRY", dict(transforms._REGISTRY))
    transforms.register("brackets")(lambda value: f"[{value}]")
    mapping = _with_key_transforms(M1, "brackets", "upper")

    record = apply_mapping(mapping, {**ROW, "customer_code": " c1 "}, "erp_to_hubspot")

    assert record.key == "[C1]"


def test_key_emptied_by_a_transform_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transforms, "_REGISTRY", dict(transforms._REGISTRY))
    transforms.register("blank")(lambda value: " ")
    mapping = _with_key_transforms(M1, "blank")

    with pytest.raises(RowRejected) as caught:
        apply_mapping(mapping, ROW, "erp_to_hubspot")

    assert caught.value.reason == "missing_key"


def test_blank_key_assigned_by_the_target_skips_the_key_transforms() -> None:
    mapping = _with_key_transforms(M2, "to_number")

    record = apply_mapping(mapping, {"acme_order_id": "  "}, "hubspot_to_erp")

    assert record.key is None


def test_rejection_by_a_key_transform_names_the_target_key_property() -> None:
    mapping = _with_key_transforms(M1, "to_number")

    with pytest.raises(RowRejected) as caught:
        apply_mapping(mapping, ROW, "erp_to_hubspot")

    assert caught.value.reason == "invalid_number"
    assert caught.value.detail == "acme_customer_id"
    assert "C001" not in str(caught.value)


@pytest.mark.parametrize("name", [None, "", "  "])
def test_empty_required_value_is_rejected(name: str | None) -> None:
    with pytest.raises(RowRejected) as caught:
        apply_mapping(M1, {**ROW, "company_name": name}, "erp_to_hubspot")

    assert caught.value.reason == "missing_required_field"
    assert caught.value.detail == "name"


def test_empty_optional_value_becomes_none_without_transform_or_map() -> None:
    mapping = _with_rule(M1, 1, transforms=("to_number",))

    record = apply_mapping(mapping, {**ROW, "country_code": " "}, "erp_to_hubspot")

    assert record.values["country"] is None


def test_transforms_run_in_order_before_the_map() -> None:
    mapping = _with_rule(M1, 1, transforms=("trim", "upper"))

    record = apply_mapping(mapping, {**ROW, "country_code": " be "}, "erp_to_hubspot")

    assert record.values["country"] == "Belgium"


def test_value_is_not_stripped_without_the_trim_transform() -> None:
    record = apply_mapping(M1, {**ROW, "phone": " 0102 "}, "erp_to_hubspot")

    assert record.values["phone"] == " 0102 "


def test_rejection_by_a_transform_names_the_target_field() -> None:
    with pytest.raises(RowRejected) as caught:
        apply_mapping(M2, {"amount": "twelve"}, "hubspot_to_erp")

    assert caught.value.reason == "invalid_number"
    assert caught.value.detail == "total"
    assert "twelve" not in str(caught.value)


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("trim", "  a b  ", "a b"),
        ("upper", "ab", "AB"),
        ("lower", "AB", "ab"),
        ("collapse_spaces", "  a \t  b ", "a b"),
        ("to_number", "1 234,50", "1234.5"),
        ("to_number", "1234.50", "1234.5"),
        ("to_number", "1\u00a0234\u202f567", "1234567"),
        ("to_number", "1234", "1234"),
        ("to_number", "-12,0", "-12"),
        ("to_number", "007,05", "7.05"),
        ("to_number", "-0,00", "0"),
        ("to_number", "100000000000000000000000000000,10", "100000000000000000000000000000.1"),
        ("to_iso_date", "05/02/2026", "2026-02-05"),
        ("to_iso_date", "2026-02-05", "2026-02-05"),
    ],
)
def test_built_in_transform(name: str, value: str, expected: str) -> None:
    assert transforms.get(name)(value) == expected


@pytest.mark.parametrize(
    "value", ["abc", "1,234.50", "1.234,50", "12 34", "1e5", "12,", ",5", "+1", "NaN", " 12", "١٢"]
)
def test_to_number_rejects_other_formats(value: str) -> None:
    with pytest.raises(RowRejected) as caught:
        transforms.get("to_number")(value)

    assert caught.value.reason == "invalid_number"
    assert value not in caught.value.detail


@pytest.mark.parametrize(
    "value", ["31/02/2026", "2026-13-01", "5/2/2026", "2026/02/05", "20260205", "0000-01-01"]
)
def test_to_iso_date_rejects_impossible_or_unknown_dates(value: str) -> None:
    with pytest.raises(RowRejected) as caught:
        transforms.get("to_iso_date")(value)

    assert caught.value.reason == "invalid_date"
    assert value not in caught.value.detail


def test_unknown_transform_name_raises_contract_error() -> None:
    with pytest.raises(ContractError, match="no_such_transform"):
        transforms.get("no_such_transform")


def test_registered_transform_is_listed_and_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transforms, "_REGISTRY", {})

    transforms.register("reverse")(lambda value: value[::-1])

    assert transforms.names() == frozenset({"reverse"})
    assert transforms.get("reverse")("ab") == "ba"


def test_registering_an_existing_name_keeps_the_first_transform() -> None:
    with pytest.raises(ContractError, match="trim"):
        transforms.register("trim")(str.upper)

    assert transforms.get("trim")(" a ") == "a"


@pytest.mark.parametrize(
    ("changes", "key"),
    [
        ({"country_code": "ZZ"}, "C001"),
        ({"company_name": ""}, "C001"),
        ({"customer_code": ""}, None),
    ],
)
def test_a_rejection_carries_the_key_once_it_is_read(
    changes: dict[str, str], key: str | None
) -> None:
    with pytest.raises(RowRejected) as caught:
        apply_mapping(M1, {**ROW, **changes}, "erp_to_hubspot")

    assert caught.value.key == key
