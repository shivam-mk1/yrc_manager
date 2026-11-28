"""Pure transition rules. Tag history and current work are independent."""
ELIGIBLE_REQUESTS = frozenset({"OPEN", "IN_PROGRESS", "PARTIALLY_FULFILLED"})
ACTIVE_PARTICIPATION = frozenset({"ACKNOWLEDGED", "WORKING", "DONOR_FOUND"})
SELF_TRANSITIONS = {
    "NOTIFIED": frozenset({"ACKNOWLEDGED", "UNAVAILABLE"}),
    "ACKNOWLEDGED": frozenset({"WORKING", "UNAVAILABLE", "WITHDRAWN"}),
    "WORKING": frozenset({"DONOR_FOUND", "WITHDRAWN"}),
    "DONOR_FOUND": frozenset({"WORKING", "WITHDRAWN"}),
    "UNAVAILABLE": frozenset(),
    "WITHDRAWN": frozenset(),
    "DONE": frozenset(),
}


def can_report(current: str, target: str, tag_active: bool) -> bool:
    if current == "NOTIFIED" and not tag_active:
        return False
    return target in SELF_TRANSITIONS.get(current, frozenset())


def can_join(current: str | None, tag_active: bool) -> bool:
    return not tag_active and current in {None, "NOTIFIED", "UNAVAILABLE", "WITHDRAWN"}
