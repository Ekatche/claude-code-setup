"""Client transforms: the only place where this project registers its own.

A mapping file refers to a transform by the name given to `register`. Each one is a pure
function from a non-empty string to a string; it rejects a value it cannot convert with
`RowRejected`. Import this module before validating or applying a mapping that uses one.
"""

from kit.mapping.transforms import register


# Example only: replace it by the transforms of your project.
@register("acme_customer_code")
def acme_customer_code(value: str) -> str:
    """Normalize an Acme ERP customer code.

    Args:
        value: Code as read from the source.

    Returns:
        The code without outer spaces, in upper case.
    """
    return value.strip().upper()
