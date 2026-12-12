"""Lossless English description of an evidence observation. No access to case IDs."""


def describe(view):
    def show(value):
        return "absent" if value is None else str(value)

    history = view["history"]
    sentences = [f"The {view['domain']} history lists {', '.join(history['accepted'])} as accepted."]
    if "last_edit" in history:
        key, edit = history["last_edit"]
        sentences.append(f"The most recent user edit marked {key} as {edit}.")
    for key, title in view["tasks"].items():
        deps = ", ".join(view["depends_on"].get(key, "")) or "no other task"
        old, new, status = view["records"][key]
        sentences.append(f"Task {key} ({title}) depends on {deps}. Its accepted revision is "
                         f"{show(old)}, current revision is {show(new)} and status is {status}.")
        for name in ("sources", "outputs"):
            if key in view[name]:
                past, now = view[name][key]
                sentences.append(f"For {key}'s {name[:-1]}, the accepted hash is {show(past)} "
                                 f"and the current hash is {show(now)}.")
    return " ".join(sentences)
