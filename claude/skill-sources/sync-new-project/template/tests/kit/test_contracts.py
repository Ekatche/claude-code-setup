"""Contract models, loader, cross-flow rules and generated schemas."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from kit.contracts.loader import load_flows, load_mapping, validate_project
from kit.contracts.models import Window
from kit.contracts.schema import export_schemas
from kit.errors import ContractError
from tests.helpers import edit_yaml

ROOT = Path(__file__).resolve().parents[2]
FIRST = "acme-companies-to-hubspot"
SECOND = "hubspot-companies-to-acme"


def test_example_project_is_valid() -> None:
    assert validate_project(ROOT) == []


def test_committed_schemas_match_the_models(tmp_path: Path) -> None:
    export_schemas(tmp_path)
    for name in ("flows.schema.json", "mapping.schema.json"):
        assert (tmp_path / name).read_text() == (ROOT / "contracts" / name).read_text()


@pytest.mark.parametrize(
    "mutation, expected",
    [
        (lambda f: f["flows"][0].update(id="Bad Id"), "id"),
        (lambda f: f["flows"][0]["trigger"].pop("cron"), "cron"),
        (lambda f: f["flows"][0]["trigger"].update(cron="* * *"), "cron"),
        (lambda f: f["flows"][1].update(after=["no-such-flow"]), "no-such-flow"),
        (lambda f: f["flows"][0].update(after=["hubspot-deals-to-acme"]), "cycle"),
        (lambda f: f["flows"][0].update(after=[FIRST]), f"'{FIRST}': after: names itself"),
        (lambda f: f["flows"][0].update(mapping="mappings/missing.yaml"), "missing.yaml"),
        (lambda f: f["flows"].append(dict(f["flows"][0])), "duplicate"),
        (lambda f: f["flows"][0].update(surprise=1), "surprise"),
        (lambda f: f["flows"][0].update(operations=[]), "operations"),
        (lambda f: f["flows"][0].update(window={"overlap_seconds": -1}), "overlap_seconds"),
        (lambda f: f["flows"][0].update(window={"max_seconds": 0}), "max_seconds"),
        (lambda f: f["flows"][0]["source"].update(min_age_seconds=-1), "min_age_seconds"),
        (lambda f: f["flows"][0].update(abort={"reject_ratio": 0}), "reject_ratio"),
        (lambda f: f["flows"][0].update(abort={"reject_ratio": 1.5}), "reject_ratio"),
        (lambda f: f["flows"][0].update(abort={"min_rows": 0}), "min_rows"),
        (lambda f: f["flows"][0].update(abort={"consecutive": 0}), "consecutive"),
        (lambda f: f["flows"][0].update(after_max_age_seconds=0), "after_max_age_seconds"),
    ],
)
def test_invalid_flows_are_reported_not_raised(
    project_copy: Path, mutation: Callable[[Any], object], expected: str
) -> None:
    edit_yaml(project_copy / "flows.yaml", mutation)
    problems = validate_project(project_copy)
    assert problems and any(expected in p for p in problems)


def test_loading_flows_refuses_every_bad_after_entry_with_its_flow(project_copy: Path) -> None:
    def break_after(document: Any) -> None:
        document["flows"][0]["after"] = ["no-such-flow", FIRST]
        document["flows"][1]["after"] = ["typo"]

    edit_yaml(project_copy / "flows.yaml", break_after)

    with pytest.raises(ContractError) as raised:
        load_flows(project_copy / "flows.yaml")

    assert raised.value.problems == [
        f"flows.yaml: flow '{FIRST}': after: unknown flow 'no-such-flow'",
        f"flows.yaml: flow '{FIRST}': after: names itself",
        "flows.yaml: flow 'hubspot-deals-to-acme': after: unknown flow 'typo'",
    ]


def test_mapping_must_name_its_flow_and_known_transforms(project_copy: Path) -> None:
    path = project_copy / f"mappings/{FIRST}.yaml"
    edit_yaml(path, lambda m: m["fields"][0].update(transforms=["no_such_transform"]))
    edit_yaml(path, lambda m: m.update(flow="another-flow"))
    problems = validate_project(project_copy)
    assert any("no_such_transform" in p for p in problems)
    assert any("another-flow" in p for p in problems)


@pytest.mark.parametrize(
    "rule, expected",
    [
        (
            {"hubspot": "acme_customer_id", "erp": "other_code"},
            "hubspot field 'acme_customer_id' is the reconciliation key",
        ),
        (
            {"hubspot": "other_property", "erp": "customer_code"},
            "erp field 'customer_code' is the reconciliation key",
        ),
        (
            {
                "hubspot": "acme_customer_id",
                "erp": "customer_code",
                "transforms": ["trim", "upper"],
            },
            "hubspot field 'acme_customer_id' is the reconciliation key",
        ),
    ],
)
def test_field_rule_on_a_key_property_is_reported(
    project_copy: Path, rule: dict[str, object], expected: str
) -> None:
    path = project_copy / f"mappings/{FIRST}.yaml"
    edit_yaml(path, lambda m: m["fields"].append({"owner": "erp", **rule}))

    problems = validate_project(project_copy)

    assert f"mappings/{FIRST}.yaml: fields.3: {expected}" in problems


def test_key_transforms_must_be_known(project_copy: Path) -> None:
    path = project_copy / f"mappings/{FIRST}.yaml"
    edit_yaml(path, lambda m: m["key"].update(transforms=["upper"]))
    assert validate_project(project_copy) == []

    edit_yaml(path, lambda m: m["key"].update(transforms=["no_such_transform"]))

    assert validate_project(project_copy) == [
        f"mappings/{FIRST}.yaml: key.transforms: unknown transform 'no_such_transform'"
    ]


def test_default_is_required_when_on_unmapped_is_default(project_copy: Path) -> None:
    path = project_copy / f"mappings/{FIRST}.yaml"
    edit_yaml(path, lambda m: m["fields"][1].update(on_unmapped="default"))
    problems = validate_project(project_copy)
    assert any("fields.1" in p and "default" in p for p in problems)

    edit_yaml(path, lambda m: m["fields"][1].update(default="France"))
    assert validate_project(project_copy) == []


@pytest.mark.parametrize(
    "content",
    [
        "",
        "- a\n- b\n",
        "just text\n",
        "a: [unclosed\n",
        "a: !!bool x\n",
        'a: !!int ""\n',
        'a: !!float ""\n',
        "a: " + "[" * 3000 + "\n",
        "a: 1" + ":00" * 200 + ".0\n",
        "a: !!timestamp x\n",
    ],
    ids=[
        "empty",
        "list",
        "scalar",
        "syntax",
        "bool",
        "int",
        "float",
        "deep",
        "overflow",
        "timestamp",
    ],
)
@pytest.mark.parametrize("name", ["flows.yaml", f"mappings/{FIRST}.yaml"])
def test_empty_file_and_non_mapping_yaml_are_reported(
    project_copy: Path, name: str, content: str
) -> None:
    (project_copy / name).write_text(content, encoding="utf-8")
    problems = validate_project(project_copy)
    assert len(problems) == 1 and problems[0].startswith(f"{name}: ")


def test_missing_and_undecodable_files_are_reported(project_copy: Path) -> None:
    (project_copy / f"mappings/{FIRST}.yaml").write_bytes(b"\xff\xfe\x00")
    assert any(FIRST in p for p in validate_project(project_copy))

    (project_copy / "flows.yaml").unlink()
    assert any(p.startswith("flows.yaml: ") for p in validate_project(project_copy))


def test_problems_do_not_echo_the_document(project_copy: Path) -> None:
    (project_copy / "flows.yaml").write_text("secret_value: [unclosed\n", encoding="utf-8")
    assert "secret_value" not in " ".join(validate_project(project_copy))


def test_loaders_raise_contract_error(tmp_path: Path) -> None:
    with pytest.raises(ContractError):
        load_flows(tmp_path / "flows.yaml")
    with pytest.raises(ContractError):
        load_mapping(tmp_path / "mapping.yaml")


def _add_second_flow(root: Path, direction: str) -> Path:
    """Declare a second flow on companies/customer and return its mapping path."""
    relative = f"mappings/{SECOND}.yaml"
    edit_yaml(
        root / "flows.yaml",
        lambda f: f["flows"].append(
            {
                "id": SECOND,
                "direction": direction,
                "mapping": relative,
                "source": {"transport": "hubspot"},
                "trigger": {"type": "manual"},
                "window": {},
                "operations": ["update"],
            }
        ),
    )
    path = root / relative
    path.write_text((root / f"mappings/{FIRST}.yaml").read_text(), encoding="utf-8")
    edit_yaml(path, lambda m: m.update(flow=SECOND))
    return path


def _invert_map(mapping: Any) -> None:
    mapping["fields"][1]["map"] = {"France": "FR", "Belgium": "BE"}


@pytest.mark.parametrize(
    "direction, adapt",
    [
        ("erp_to_hubspot", lambda m: None),
        ("hubspot_to_erp", _invert_map),
    ],
)
def test_consistent_flows_on_one_object_are_valid(
    project_copy: Path, direction: str, adapt: Callable[[Any], object]
) -> None:
    edit_yaml(_add_second_flow(project_copy, direction), adapt)
    assert validate_project(project_copy) == []


@pytest.mark.parametrize(
    "direction, mutation, expected",
    [
        ("erp_to_hubspot", lambda m: m["key"].update(erp="other_code"), "key"),
        ("erp_to_hubspot", lambda m: m["fields"][0].update(owner="hubspot"), "owner"),
        ("erp_to_hubspot", lambda m: m["fields"][1]["map"].update(FR="Francia"), "map"),
        ("hubspot_to_erp", lambda m: None, "inverse"),
        ("hubspot_to_erp", lambda m: m["fields"][1].pop("map"), "inverse"),
    ],
)
def test_flows_on_one_object_must_agree_on_key_owner_and_maps(
    project_copy: Path, direction: str, mutation: Callable[[Any], object], expected: str
) -> None:
    edit_yaml(_add_second_flow(project_copy, direction), mutation)
    problems = validate_project(project_copy)
    assert any(expected in p for p in problems)


def test_non_invertible_map_is_reported_between_opposite_flows(project_copy: Path) -> None:
    merged = {"FR": "France", "MC": "France"}
    first = project_copy / f"mappings/{FIRST}.yaml"
    edit_yaml(first, lambda m: m["fields"][1].update(map=merged))
    assert validate_project(project_copy) == []

    second = _add_second_flow(project_copy, "hubspot_to_erp")
    edit_yaml(second, lambda m: m["fields"][1].update(map={"France": "FR"}))
    assert any("cannot be inverted" in p for p in validate_project(project_copy))


def test_field_pair_present_in_one_mapping_only_is_accepted(project_copy: Path) -> None:
    second = _add_second_flow(project_copy, "hubspot_to_erp")
    edit_yaml(second, lambda m: m.update(fields=[m["fields"][0]]))
    assert validate_project(project_copy) == []


@pytest.mark.parametrize("transport", ["sftp", "local"])
def test_write_back_to_a_file_source_needs_a_write_back_target(
    project_copy: Path, transport: str
) -> None:
    flows = project_copy / "flows.yaml"
    mapping = project_copy / f"mappings/{FIRST}.yaml"
    edit_yaml(flows, lambda f: f["flows"][0]["source"].update(transport=transport))
    edit_yaml(mapping, lambda m: m.update(write_back={"erp": "hubspot_id"}))
    assert any("write_back_target" in p for p in validate_project(project_copy))

    edit_yaml(flows, lambda f: f["flows"][0].update(write_back_target="outgoing/ids.csv"))
    assert validate_project(project_copy) == []


def test_schedule_without_cron_is_valid_only_for_a_chained_flow(project_copy: Path) -> None:
    flows = project_copy / "flows.yaml"
    edit_yaml(flows, lambda f: f["flows"][1]["trigger"].pop("cron"))
    assert validate_project(project_copy) == []

    edit_yaml(flows, lambda f: f["flows"][1].pop("after"))
    assert any("cron" in p for p in validate_project(project_copy))


@pytest.mark.parametrize(
    "name, anchor, repeated",
    [
        ("flows.yaml", "version: 1\n", "version: 1\n"),
        ("flows.yaml", "    direction: erp_to_hubspot\n", "    direction: hubspot_to_erp\n"),
        (f"mappings/{FIRST}.yaml", "version: 1\n", "fields: []\n"),
        (f"mappings/{FIRST}.yaml", "    owner: erp\n", "    owner: hubspot\n"),
    ],
    ids=["flows-top", "flows-nested", "mapping-top", "mapping-field"],
)
def test_repeated_yaml_key_is_reported(
    project_copy: Path, name: str, anchor: str, repeated: str
) -> None:
    path = project_copy / name
    text = path.read_text(encoding="utf-8")
    assert anchor in text
    path.write_text(text.replace(anchor, anchor + repeated, 1), encoding="utf-8")
    problems = validate_project(project_copy)
    assert len(problems) == 1
    assert problems[0].startswith(f"{name}: invalid YAML at line ")
    assert "repeated key" in problems[0]


def test_merge_keys_may_be_overridden(project_copy: Path) -> None:
    path = project_copy / f"mappings/{FIRST}.yaml"
    text = path.read_text(encoding="utf-8")
    head = text[: text.index("fields:")]
    fields = (
        "fields:\n"
        "  - &base {hubspot: name, erp: company_name, owner: erp}\n"
        "  - &second {<<: *base, hubspot: city, erp: city}\n"
        "  - {<<: *second, hubspot: zip, erp: zip_code}\n"
    )
    path.write_text(head + fields, encoding="utf-8")
    assert validate_project(project_copy) == []


@pytest.mark.parametrize(
    "side, rule",
    [
        ("hubspot", {"hubspot": "name", "erp": "other_name", "owner": "erp"}),
        ("erp", {"hubspot": "other_name", "erp": "company_name", "owner": "erp"}),
    ],
)
def test_field_used_by_two_rules_is_reported(
    project_copy: Path, side: str, rule: dict[str, str]
) -> None:
    path = project_copy / f"mappings/{FIRST}.yaml"
    edit_yaml(path, lambda m: m["fields"].append(rule))
    problems = validate_project(project_copy)
    assert problems == [
        f"mappings/{FIRST}.yaml: fields: {side} field '{rule[side]}' is used by several rules"
    ]


def test_conflicting_duplicate_pair_is_reported(project_copy: Path) -> None:
    path = project_copy / f"mappings/{FIRST}.yaml"
    rule = {"hubspot": "name", "erp": "company_name", "owner": "hubspot"}
    edit_yaml(path, lambda m: m["fields"].insert(0, rule))
    problems = validate_project(project_copy)
    assert any("hubspot field 'name'" in p for p in problems)
    assert any("erp field 'company_name'" in p for p in problems)


@pytest.mark.parametrize("overlap", [3600, 3601])
def test_a_window_whose_overlap_reaches_its_maximum_is_refused(overlap: int) -> None:
    with pytest.raises(ValidationError, match=r"overlap_seconds .* max_seconds"):
        Window(overlap_seconds=overlap, max_seconds=3600)


def test_a_window_overlap_just_under_its_maximum_is_accepted() -> None:
    assert Window(overlap_seconds=3599, max_seconds=3600).overlap_seconds == 3599
