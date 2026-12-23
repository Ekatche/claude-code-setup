"""Example ERP adapter: the orders API of Acme ERP. Replace it by the adapter of your ERP.

A `POST` whose answer never arrives, after the ERP committed the order, cannot be told from one
that did nothing: the next run creates the order again. Only the ERP can settle it, with an
idempotency key on the creation or a lookup before it. The kit cannot.
"""

import re
from collections.abc import Sequence

from pydantic import BaseModel, Field, ValidationError

from kit.errors import PartialWrite, TransportError
from kit.mapping.engine import MappedRecord
from kit.runner.ports import WriteOutcome
from kit.transports.rest import HttpJsonClient

# What may stand in one segment of a path.
_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
# A 4xx that is not about one record: the token, a timeout or the rate limit.
_OUTAGE_STATUSES = (401, 403, 408, 429)


class _Created(BaseModel):
    """Answer to the creation of an order."""

    id: str = Field(min_length=1)


class AcmeOrderTarget:
    """`RecordTarget` over `POST /orders` and `PUT /orders/<number>`."""

    def __init__(self, client: HttpJsonClient) -> None:
        self._client = client

    def existing(
        self, keys: Sequence[str], fields: Sequence[str]
    ) -> dict[str, dict[str, str | None]]:
        """Refuse: the API cannot read an order, so no field can be written `if_empty`.

        Raises:
            TransportError: `existing_unsupported`.
        """
        raise TransportError("existing_unsupported")

    def write(
        self, records: Sequence[MappedRecord], operations: frozenset[str]
    ) -> list[WriteOutcome]:
        """See `RecordTarget.write`. A record without key is a create.

        Raises:
            PartialWrite: The ERP as a whole failed after some records were handled.
            TransportError: The ERP as a whole failed on the first record.
        """
        outcomes: list[WriteOutcome] = []
        for record in records:
            try:
                outcomes.append(self._write(record, operations))
            except TransportError as error:
                if not outcomes:
                    raise
                raise PartialWrite(outcomes, error) from error
        return outcomes

    def _write(self, record: MappedRecord, operations: frozenset[str]) -> WriteOutcome:
        key = record.key
        if ("create" if key is None else "update") not in operations:
            return WriteOutcome(key, None, False, "operation_not_allowed")
        if key is not None and (not _SEGMENT.fullmatch(key) or key in (".", "..")):
            return WriteOutcome(key, None, False, "invalid_path_value")
        try:
            if key is None:
                return WriteOutcome(None, self._create(record), True, None)
            # Replaying an update changes nothing more; replaying a create makes a second order.
            self._client.send_json("PUT", f"/orders/{key}", dict(record.values), idempotent=True)
        except TransportError as error:
            status = error.status
            # The ERP did the write; only its answer cannot be read.
            if status is not None and 200 <= status < 300:
                return WriteOutcome(key, key, key is None, None)
            if status is None or not 400 <= status < 500 or status in _OUTAGE_STATUSES:
                raise
            return WriteOutcome(key, None, False, f"http_{status}")
        return WriteOutcome(key, key, False, None)

    def _create(self, record: MappedRecord) -> str | None:
        """Create an order; `None` when the answer holds no id."""
        answer = self._client.send_json("POST", "/orders", dict(record.values), idempotent=False)
        try:
            return _Created.model_validate(answer).id
        except ValidationError:
            return None  # the runner records `missing_target_id`
