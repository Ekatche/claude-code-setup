import json
from pathlib import Path

import pytest

from lib.config import ConfigError
from lib.mapping import load_mapping, to_erp, to_hubspot

GOOD = {
    "object": "companies",
    "key": {"erp": "code_client", "hubspot": "erp_id"},
    "fields": {"raison_sociale": "name", "ville": "city", "ca_annuel": "annualrevenue"},
}
ROW = {"code_client": "C001", "raison_sociale": "Acme", "ville": "Lyon", "ca_annuel": "1 200"}


def test_a_row_gives_the_mapped_properties() -> None:
    mapping = load_mapping("mappings/to_hubspot/companies.json")
    properties = to_hubspot(ROW, mapping, {"ca_annuel": lambda text: text.replace(" ", "")})
    assert properties == {
        "erp_id": "C001",
        "name": "Acme",
        "city": "Lyon",
        "annualrevenue": "1200",
    }
    assert to_erp({**properties, "city": None}, mapping) == {
        **ROW,
        "ville": "",
        "ca_annuel": "1200",
    }


def test_a_row_without_its_key_is_refused() -> None:
    mapping = load_mapping("mappings/to_hubspot/companies.json")
    with pytest.raises(ValueError, match='the key column "code_client" is empty'):
        to_hubspot({**ROW, "code_client": " "}, mapping)


def test_a_mapping_with_a_wrong_shape_fails_when_loaded(tmp_path: Path) -> None:
    path = tmp_path / "wrong.json"
    for content in (
        {name: GOOD[name] for name in ("object", "fields")},
        {**GOOD, "fields": {}},
        {**GOOD, "fields": {"ville": "city", "commune": "city"}},
    ):
        path.write_text(json.dumps(content))
        with pytest.raises(ConfigError, match="wrong.json"):
            load_mapping(str(path))
    with pytest.raises(ConfigError, match='does not list column "renamed"'):
        load_mapping("mappings/to_hubspot/companies.json", converted=["renamed"])
