"""Shared names for the recovery-under-change study."""

PROTOCOL_VERSION = "recovery-study-0.1"

FIELDS = (
    "supplier.status",
    "supplier.contact_email",
    "price.unit_price_minor",
    "policy.max_order_total_minor",
    "approval.revoked",
    "order.delivery_note",
)

# Facts the approval explicitly depends on (declared on the approval record).
DEPENDENCIES = (
    "supplier.status",
    "price.unit_price_minor",
    "policy.max_order_total_minor",
    "approval.revoked",
)


class StudyError(ValueError):
    """Invalid study input or tool use; the simulated ERP state is unchanged."""
