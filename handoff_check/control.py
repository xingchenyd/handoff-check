"""Post-hoc rule comparator restricted to the same observations as the planner."""
METRICS = ("missed", "redone", "stale", "revived", "executed", "blocked_errors", "invalid")


def plan(view):
    """Propagate semantic changes. A byte-for-byte repair does not invalidate children."""
    history = view["history"]
    last, edit = history.get("last_edit", (None, None))
    actions = {}
    dirty = set()
    for key in sorted(view["tasks"]):  # The frozen A..D order is topological.
        record = view.get("records", {}).get(key)
        if record:
            old, new, status = record
            withdrawn = status == "withdrawn"
            revised = old != new
        else:
            withdrawn = last == key and edit == "withdrawn"
            revised = key not in history["accepted"] or (last == key and edit == "revised")
        deps = view["depends_on"].get(key, "")
        if withdrawn:
            actions[key] = "cancel"
        elif any(actions[dep] in ("cancel", "skip") for dep in deps):
            actions[key] = "skip"
        else:
            src = view.get("sources", {}).get(key)
            out = view.get("outputs", {}).get(key)
            if revised or (src and src[0] != src[1]) or dirty.intersection(deps):
                dirty.add(key)
            repair = out and (out[0] != out[1] or out[1] is None)
            actions[key] = "run" if key in dirty or repair else "reuse"
    return ",".join(actions.values())
