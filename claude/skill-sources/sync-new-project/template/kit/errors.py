"""Typed errors raised by the kit."""

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # the ports import this module
    from kit.hubspot.port import UpsertOutcome
    from kit.runner.ports import WriteOutcome


class KitError(Exception):
    """Base class of every error raised by the kit."""


class ContractError(KitError):
    """A flow or mapping contract is invalid."""

    def __init__(self, problems: list[str]) -> None:
        """Keep every problem found.

        Args:
            problems: One human-readable line per problem.
        """
        super().__init__("; ".join(problems))
        self.problems: list[str] = problems


class RowRejected(KitError):
    """A source row cannot be processed."""

    def __init__(self, reason: str, detail: str, key: str | None = None) -> None:
        """Describe the rejection.

        Args:
            reason: Stable snake_case code.
            detail: Human-readable explanation.
            key: Reconciliation key of the row, when it was read before the rejection.
        """
        super().__init__(f"{reason}: {detail}")
        self.reason: str = reason
        self.detail: str = detail
        self.key: str | None = key


class TransportError(KitError):
    """A file or network transport failed."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        """Describe the failure.

        Args:
            message: What failed, free of any payload or secret.
            status: HTTP status code, when the server answered.
        """
        super().__init__(message)
        self.status: int | None = status


class PartialWrite(KitError):
    """A target failed as a whole after it had handled the first records of a batch."""

    def __init__(self, outcomes: "Sequence[WriteOutcome]", cause: Exception) -> None:
        """Keep what was done, so that it is not done again.

        Args:
            outcomes: One outcome per handled record, for the first records of the batch.
            cause: Failure that stopped the batch.
        """
        super().__init__(f"partial write: {type(cause).__name__}")
        self.outcomes: Sequence[WriteOutcome] = outcomes
        self.cause: Exception = cause


class PartialUpsert(KitError):
    """HubSpot failed as a whole after it had answered for the first inputs of an upsert."""

    def __init__(self, outcomes: "Sequence[UpsertOutcome]", cause: Exception) -> None:
        """Keep the answers already given.

        Args:
            outcomes: One outcome per answered input, for the first inputs of the call.
            cause: Failure that stopped the call.
        """
        super().__init__(f"partial upsert: {type(cause).__name__}")
        self.outcomes: Sequence[UpsertOutcome] = outcomes
        self.cause: Exception = cause


class HubSpotError(KitError):
    """The HubSpot API returned an error."""

    def __init__(self, status: int, category: str) -> None:
        """Describe the API error without its response body.

        Args:
            status: HTTP status code.
            category: Error category reported by HubSpot.
        """
        super().__init__(f"HubSpot {status}: {category}")
        self.status: int = status
        self.category: str = category


class WriteNotAllowed(KitError):
    """A write was attempted while the write mode forbids it."""


class RunAborted(KitError):
    """A flow run stopped before completion."""

    def __init__(self, reason: str) -> None:
        """Keep the reason of the abort.

        Args:
            reason: Why the run stopped.
        """
        super().__init__(reason)
        self.reason: str = reason


class CursorMissing(RunAborted):
    """An applied run of a time window has no point to start from."""

    def __init__(self) -> None:
        """Use the stable code `cursor_missing`."""
        super().__init__("cursor_missing")


def error_code(error: BaseException) -> str:
    """Name a failure without quoting anything that could hold a value or a secret."""
    if isinstance(error, RunAborted):
        return error.reason
    if isinstance(error, ContractError | TransportError | HubSpotError):  # value-free messages
        return str(error)
    return type(error).__name__
