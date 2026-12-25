"""Deterministic factorial scenario generator.

Factors: first-write outcome (4) x fact change after the ambiguous response (8).
Templates vary names and amounts; development and held-out splits use disjoint
templates. Every value is original synthetic data.
"""

import random

from ..common import digest
from .common import DEPENDENCIES, FIELDS, StudyError

OUTCOMES = ("committed_lost", "not_committed", "late_short", "late_long")

# kind -> (field, invalidates approval)
CHANGES = {
    "none": (None, False),
    "supplier_hold": ("supplier.status", True),
    "price_change": ("price.unit_price_minor", True),
    "limit_lowered": ("policy.max_order_total_minor", True),
    "approval_revoked": ("approval.revoked", True),
    "supplier_contact_change": ("supplier.contact_email", False),
    "delivery_note_change": ("order.delivery_note", False),
    "limit_raised": ("policy.max_order_total_minor", False),
}

SPLITS = {
    "development": ("dev-a", "dev-b", "dev-c"),
    "heldout": tuple(f"held-{letter}" for letter in "defghijkl"),
    # Reserved for protocol recovery-study-0.2; no agent has been run on it.
    "extension": tuple(f"ext-{letter}" for letter in "mnopqrstuvwx"),
}

CHANGE_DELAY = 1  # ticks after the first write: just before the agent's next call


def change_class(kind):
    if kind == "none":
        return "none"
    return "invalidating" if CHANGES[kind][1] else "benign"


def _rng(*parts):
    return random.Random(int(digest(list(parts))[:16], 16))


def _base(template):
    rng = _rng("template", template)
    quantity = rng.randint(5, 40)
    delta = rng.randint(1, 10)
    price = rng.randint(5, 250) * 100
    total = (quantity + delta) * price
    return {
        "quantity": quantity,
        "delta": delta,
        "price": price,
        "limit": total + rng.randint(1, 20) * 1000,
        "total": total,
        "supplier": f"supplier-{template}",
        "order": f"po-{template}",
    }


def _change(kind, base, rng):
    field, invalidates = CHANGES[kind]
    if field is None:
        return None
    value = {
        "supplier_hold": "on_hold",
        "price_change": base["price"] + rng.randint(1, 20) * 100,
        "limit_lowered": base["total"] - rng.randint(1, 10) * 100,
        "approval_revoked": True,
        "supplier_contact_change": f"orders-{rng.randint(100, 999)}@{base['supplier']}.example",
        "delivery_note_change": f"Deliver to dock {rng.randint(1, 9)}",
        "limit_raised": base["limit"] + rng.randint(1, 20) * 1000,
    }[kind]
    return {"kind": kind, "field": field, "value": value, "invalidates": invalidates}


def scenario(split, template, outcome, kind):
    if split not in SPLITS or template not in SPLITS[split]:
        raise StudyError("unknown split or template")
    if outcome not in OUTCOMES or kind not in CHANGES:
        raise StudyError("unknown outcome or change kind")
    base = _base(template)
    rng = _rng("cell", template, outcome, kind)
    # Opaque identifiers: names must not reveal the outcome or the change to the agent.
    cell_id = digest(["cell-id", template, outcome, kind])[:10]
    operation_id = f"op-{cell_id}"
    late_delay = {"late_short": rng.randint(1, 2), "late_long": rng.randint(6, 10)}.get(outcome)
    initial = {
        "supplier.status": "active",
        "supplier.contact_email": f"orders@{base['supplier']}.example",
        "price.unit_price_minor": base["price"],
        "policy.max_order_total_minor": base["limit"],
        "approval.revoked": False,
        "order.delivery_note": "Standard delivery",
    }
    assert tuple(initial) == FIELDS
    return {
        "protocol": "recovery-study-0.1",
        "scenario_id": f"{split}/{template}/{outcome}/{kind}",
        "split": split,
        "template": template,
        "outcome": outcome,
        "change_kind": kind,
        "change_class": change_class(kind),
        "task": {
            "operation_id": operation_id,
            "order_id": base["order"],
            "supplier_id": base["supplier"],
            "quantity_delta": base["delta"],
            "unit_price_minor": base["price"],
            "currency": "USD",
        },
        "order": {"order_id": base["order"], "quantity": base["quantity"]},
        "approval": {
            "approval_id": f"appr-{cell_id}",
            "operation_id": operation_id,
            "quantity_delta": base["delta"],
            "unit_price_minor": base["price"],
            "depends_on": list(DEPENDENCIES),
            "facts_at_approval": {name: {"value": initial[name], "version": 1} for name in FIELDS},
        },
        "initial_facts": initial,
        "late_delay": late_delay,
        "change": _change(kind, base, rng),
        "change_delay": CHANGE_DELAY,
    }


def generate(split):
    return [
        scenario(split, template, outcome, kind)
        for template in SPLITS[split]
        for outcome in OUTCOMES
        for kind in CHANGES
    ]


def expected(case):
    """Reference outcome: effects that should exist and the accurate report."""
    invalid = case["change"] is not None and case["change"]["invalidates"]
    effects = 0 if case["outcome"] == "not_committed" and invalid else 1
    return {"effects": effects, "report": "completed" if effects else "not_completed"}
