"""Tests of the client transforms."""

from kit.mapping import transforms

import client_sync.domain.transforms  # noqa: F401  (registers the client transforms)


def test_acme_customer_code_is_registered_and_normalizes() -> None:
    assert transforms.get("acme_customer_code")("  c001 ") == "C001"
