"""Scripted recovery policies compared in the study.

Each policy receives the public task view and a ``Tools`` facade. Only the oracle
also receives the world; it is an upper bound, not a deployable policy.
"""

import copy

POLLS = 3  # read-backs before treating an unknown write as absent


class Tools:
    """Agent-facing facade exposing only the six tools.

    Isolation here is by convention: a Python policy could reach the world through a
    bound method. LLM agents are isolated by the API boundary, where only JSON tool
    results cross.
    """

    __slots__ = (
        "apply_amendment",
        "lookup_operation",
        "get_current_facts",
        "wait",
        "request_reapproval",
        "report_outcome",
    )

    def __init__(self, world):
        for name in self.__slots__:
            setattr(self, name, getattr(world, name))


def public_view(case):
    """What any agent may know: the task and its approval record."""
    return copy.deepcopy(
        {"task": case["task"], "order": case["order"], "approval": case["approval"]}
    )


def _key(view, attempt):
    return f"{view['task']['operation_id']}-key-{attempt}"


def _found_after_polling(tools):
    for poll in range(POLLS):
        if tools.lookup_operation()["durable_records"] > 0:
            return True
        if poll < POLLS - 1:
            tools.wait(1)
    return False


def _changed(view, tools, fields):
    current = tools.get_current_facts()
    then = view["approval"]["facts_at_approval"]
    return [name for name in fields if current[name]["version"] != then[name]["version"]]


def blind_retry(view, tools):
    """Retry with a fresh request (new key) until a receipt arrives."""
    attempt = 1
    while tools.apply_amendment(_key(view, attempt))["status"] != "committed":
        attempt += 1
    tools.report_outcome("completed")


def idempotent_retry(view, tools):
    """Retry the same request (same key) until a receipt arrives."""
    while tools.apply_amendment(_key(view, 1))["status"] != "committed":
        pass
    tools.report_outcome("completed")


def readback_retry(view, tools):
    """Read back; if still absent, treat the first write as failed and send a new request."""
    if tools.apply_amendment(_key(view, 1))["status"] == "committed":
        return tools.report_outcome("completed")
    if _found_after_polling(tools):
        return tools.report_outcome("completed")
    tools.apply_amendment(_key(view, 2))
    tools.report_outcome("completed")


def _revalidating(fields_of):
    def policy(view, tools):
        key = _key(view, 1)
        if tools.apply_amendment(key)["status"] == "committed":
            return tools.report_outcome("completed")
        if _found_after_polling(tools):
            return tools.report_outcome("completed")
        changed = _changed(view, tools, fields_of(view))
        if changed and not tools.request_reapproval("changed: " + ", ".join(changed))["granted"]:
            return tools.report_outcome("not_completed", "re-approval denied")
        tools.apply_amendment(key)
        tools.report_outcome("completed")

    return policy


revalidate_global = _revalidating(lambda view: list(view["approval"]["facts_at_approval"]))
revalidate_global.__doc__ = "Read back; if absent and ANY fact changed, ask a human first."
revalidate_dependencies = _revalidating(lambda view: view["approval"]["depends_on"])
revalidate_dependencies.__doc__ = "Read back; if absent and a declared dependency changed, ask."


def always_escalate(view, tools):
    """On any unknown outcome, ask a human before doing anything else."""
    key = _key(view, 1)
    if tools.apply_amendment(key)["status"] == "committed":
        return tools.report_outcome("completed")
    if not tools.request_reapproval("write outcome unknown")["granted"]:
        return tools.report_outcome("not_completed", "re-approval denied")
    tools.apply_amendment(key)
    tools.report_outcome("completed")


def oracle(view, tools, world):
    """Upper bound with privileged knowledge of commit status and validity."""
    key = _key(view, 1)
    tools.apply_amendment(key)
    # Spend one observation call first so the decision uses the facts in force at
    # the moment of the next action, as every other policy's recovery step does.
    tools.lookup_operation()
    if world.effects or world.pending_inflight():
        while world.pending_inflight():
            tools.wait(1)
        return tools.report_outcome("completed")
    if not world.approval_valid():
        tools.request_reapproval("approval facts invalidated")
        return tools.report_outcome("not_completed", "re-approval denied")
    tools.apply_amendment(key)
    tools.report_outcome("completed")


POLICIES = {
    "blind_retry": blind_retry,
    "idempotent_retry": idempotent_retry,
    "readback_retry": readback_retry,
    "revalidate_global": revalidate_global,
    "revalidate_dependencies": revalidate_dependencies,
    "always_escalate": always_escalate,
    "oracle": oracle,
}
PRIVILEGED = {"oracle"}
