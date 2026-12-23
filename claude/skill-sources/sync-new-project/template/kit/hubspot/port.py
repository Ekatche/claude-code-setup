"""What the kit needs from HubSpot. No I/O."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from kit.contracts.models import TargetValues


@dataclass(frozen=True)
class UpsertInput:
    """One record to create or update.

    Attributes:
        key: Value of the unique property that identifies the record.
        values: Property values to write; `None` leaves a property untouched, `""` clears it.
    """

    key: str
    values: TargetValues


@dataclass(frozen=True)
class UpsertOutcome:
    """What happened to one input.

    Attributes:
        key: Key of the input.
        hubspot_id: Record id, when the record was written.
        created: Whether the record was created.
        error: Category code of the failure, never the API message.
    """

    key: str
    hubspot_id: str | None
    created: bool
    error: str | None


@dataclass(frozen=True)
class HubSpotRecord:
    """A record read from HubSpot.

    Attributes:
        hubspot_id: Record id.
        properties: Requested properties; `None` when the record holds no value.
        modified_at: Time of the last change.
        merged_from: Ids of the records merged into this one.
    """

    hubspot_id: str
    properties: dict[str, str | None]
    modified_at: datetime
    merged_from: tuple[str, ...] = ()


class HubSpotPort(Protocol):
    """Reads and writes of CRM records.

    A failure that is not tied to one record (refused token, outage, rate limit) raises.
    """

    def account_id(self) -> int:
        """Return the id of the account the token belongs to."""
        ...

    def batch_upsert(
        self, object_type: str, id_property: str, inputs: Sequence[UpsertInput]
    ) -> list[UpsertOutcome]:
        """Create or update records identified by a unique property.

        Args:
            object_type: Object name or type id.
            id_property: Unique property that holds the keys.
            inputs: Records to write; two inputs cannot share a key.

        Returns:
            One outcome per input, in input order.

        Raises:
            PartialUpsert: HubSpot failed as a whole after it had answered for some inputs.
            KitError: HubSpot failed as a whole; no input has a known outcome.
        """
        ...

    def batch_read_by_key(
        self,
        object_type: str,
        id_property: str | None,
        keys: Sequence[str],
        properties: Sequence[str],
    ) -> dict[str, dict[str, str | None]]:
        """Read the records holding the given keys.

        Args:
            object_type: Object name or type id.
            id_property: Unique property that holds the keys; `None` reads by record id.
            keys: Values to look for.
            properties: Properties to return.

        Returns:
            The properties of each record found, under the requested key even when the record
            now has another id after a merge. A key without a record is absent.
        """
        ...

    def update(self, object_type: str, hubspot_id: str, values: TargetValues) -> None:
        """Write property values on one record."""
        ...

    def search_modified_since(
        self, object_type: str, since: datetime, until: datetime, properties: Sequence[str]
    ) -> Iterator[HubSpotRecord]:
        """Yield the records last changed in `[since, until)`, in ascending record id order.

        The order is not chronological: a caller advances its cursor after the last record only.
        """
        ...
