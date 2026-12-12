"""Frozen transfer fixtures. Observations never contain planner decisions or score keys."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
import json
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from .core import Stale, Ticket, Workspace, digest

ACTION_GUIDE = """Return a JSON object mapping each supplied case key to a string of four comma-separated actions in A,B,C,D order, e.g. "run,reuse,cancel,run". No prose.
Use cancel for a withdrawn task, skip for a live task transitively blocked by withdrawal. Otherwise run pending or revised tasks, tasks whose source changed and all their dependants. Also run tasks with missing or altered outputs. Repairing only a damaged output restores identical bytes, so do NOT rerun its dependants for that repair. Reuse all other accepted tasks. No speculative reruns.
history is a lossy summary with only the latest user edit. When supplied, records take precedence and list [accepted revision,current revision,live/withdrawn]. sources and outputs show [accepted hash,current hash]; null means absent. If evidence is unavailable, assume no unreported change."""


@dataclass(frozen=True)
class _Case:
    id: str
    domain: str
    label: str
    edits: tuple = ()
    pending: bool = False


_W, _C = "warehouse", "conference"
_KEYS = "ABCD"
_CASES = (
    _Case("wh_01", _W, "采购任务原样交接"),
    _Case("wh_02", _W, "撤销独立标签", (("cancel", "C"),)),
    _Case("wh_03", _W, "仓库补录盘点数量", (("source", "A", (7, 3)),)),
    _Case("wh_04", _W, "需求文件丢失，补齐后复用采购单", (("lost", "B"),)),
    _Case("wh_05", _W, "撤回标签并修订安全余量",
          (("cancel", "C"), ("revise", "B", 12))),
    _Case("wh_06", _W, "撤回需求并修改标签来源", (("cancel", "B"), ("source", "C", "South"))),
    _Case("cf_01", _C, "会议延后，校验两级依赖", (("source", "A", 630),)),
    _Case("cf_02", _C, "恢复被改写的议程时段", (("damage", "B"),)),
    _Case("cf_03", _C, "会议安排无变化"),
    _Case("cf_04", _C, "撤销开场安排，后续日历阻塞", (("cancel", "A"),)),
    _Case("cf_05", _C, "取消日历、调整议程时长并补齐会场文件",
          (("cancel", "D"), ("revise", "B", 90), ("lost", "C"))),
    _Case("cf_06", _C, "待发布日历遇到调时、换场和撤销会场",
          (("source", "A", 660), ("source", "C", "West"),
           ("cancel", "C"), ("revise", "B", 75)), pending=True),
)

_SPECS = {
    _W: (("stock", "", [6, 4, 8]), ("demand", "", [25, 10, 9]),
         ("warehouse label", "", "North"), ("carton purchase", "AB", None)),
    _C: (("start", "", 540), ("agenda slot", "A", None),
         ("room", "", "East"), ("calendar", "BC", None)),
}


def cases():
    return [dict(id=c.id, domain=c.domain, label=c.label) for c in _CASES]


def _case(case_id):
    try:
        return next(c for c in _CASES if c.id == case_id)
    except StopIteration:
        raise ValueError("Unknown transfer case") from None


def _value(blob):
    return json.loads(blob)


def _encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def _worker(t: Ticket):
    """Render one document with only this worker's inputs and accepted predecessors."""
    src = _value(next(iter(t.inputs.values()))) if t.inputs else None
    prior = {k: _value(v) for k, v in t.dependencies.items()}
    if t.request["domain"] == _W:
        if t.id == "A":
            return _encode(sum(src))
        if t.id == "B":
            return _encode(sum(src) + t.request["parameter"])
        if t.id == "C":
            return _encode(f"Ship to {src}")
        return _encode({"cartons": (max(prior["B"] - prior["A"], 0) + 5) // 6})
    if t.id == "A":
        return _encode(src)
    if t.id == "B":
        return _encode([prior["A"], prior["A"] + t.request["parameter"]])
    if t.id == "C":
        return _encode(src)
    start, end = prior["B"]
    return _encode(f"{start//60:02}:{start%60:02}-{end//60:02}:{end%60:02} {prior['C']}")


def _reference(ws, domain, rows):
    """Recompute business truth directly from the source documents, without the DAG planner."""
    def raw(k):
        return json.loads(ws.file(f"{k}.json").read_text(encoding="utf-8"))

    param = rows["B"]["request"]["parameter"]
    if domain == _W:
        inventory = sum(raw("A"))
        need = sum([param, *raw("B")])
        values = [inventory, need, "Ship to " + raw("C"),
                  {"cartons": max(0, ceil((need - inventory) / 6))}]
    else:
        from datetime import datetime, timedelta
        start = raw("A")
        room = raw("C")
        a = datetime(2026, 1, 1) + timedelta(minutes=start)
        b = a + timedelta(minutes=param)
        values = [start, [start, start + param], room, f"{a:%H:%M}-{b:%H:%M} {room}"]
    return {k: _encode(v) for k, v in zip(_KEYS, values)}


def _rows(ws):
    # Exclude internal status decisions even when building the independent oracle.
    return {row["id"]: {k: row[k] for k in ("title", "deps", "revision", "request",
            "active", "inputs", "receipt")} for row in ws.snapshot()["tasks"]}


def _run(ws, key, owner, truth):
    ticket = ws.claim(key, owner)
    ws.deliver(ticket, _worker(ticket), lambda t, data: data == truth[t.id])
    return ws.read(key)


@lru_cache(maxsize=len(_CASES))
def _freeze(case):
    """Cache immutable files only. Each observer and each arm reopens an independent copy."""
    with TemporaryDirectory(prefix="hc-seed-") as folder:
        ws = Workspace(folder)
        for key, (title, deps, value) in zip(_KEYS, _SPECS[case.domain]):
            inputs = []
            if value is not None:
                inputs.append(f"{key}.json")
                ws.file(inputs[0]).write_bytes(_encode(value))
            spec = {"domain": case.domain}
            if key == "B":
                spec["parameter"] = 3 if case.domain == _W else 60
            ws.add(key, title, spec, inputs=inputs, deps=deps)
        truth = _reference(ws, case.domain, _rows(ws))
        for key in _KEYS:
            if not case.pending or key != "D":
                _run(ws, key, "original", truth)
        for kind, key, *args in case.edits:
            if kind == "cancel":
                ws.cancel(key)
            elif kind == "revise":
                ws.revise(key, {"domain": case.domain, "parameter": args[0]})
            elif kind == "source":
                ws.file(f"{key}.json").write_bytes(_encode(args[0]))
            else:
                file = ws.file(_rows(ws)[key]["receipt"]["path"])
                if kind == "lost":
                    file.rename(ws.file("archive.txt"))
                elif kind == "damage":
                    file.write_bytes(_encode(999 if key == "A" else [50, 60]))
                else:
                    raise ValueError(kind)
        return tuple((p.relative_to(ws.root), p.read_bytes())
                     for p in ws.root.rglob("*") if p.is_file())


@contextmanager
def _replay(case):
    with TemporaryDirectory(prefix="hc-transfer-") as folder:
        root = Path(folder)
        for name, body in _freeze(case):
            (root / name).parent.mkdir(exist_ok=True, parents=True)
            (root / name).write_bytes(body)
        yield Workspace(root)


def _artifact(ws, task):
    rec = task["receipt"]
    if rec and ws.file(rec["path"]).is_file():
        return ws.file(rec["path"]).read_bytes()
    return None


def observe(case_id: str, arm: str) -> dict:
    """Project only history, request records and raw hash pairs. No case key or fault name."""
    if arm not in ("baseline", "structured", "evidence"):
        raise ValueError("Expected baseline, structured or evidence")
    case = _case(case_id)
    with _replay(case) as ws:
        rows = _rows(ws)
        events = ws.snapshot()["events"]
        edits = [e for e in events if e["kind"] in {"cancel", "revise"}]
        accepted = "".join(e["id"] for e in events if e["kind"] == "accept")
        history = {"accepted": accepted}
        if edits:
            history["last_edit"] = [edits[-1]["id"],
                                    "withdrawn" if edits[-1]["kind"] == "cancel" else "revised"]
        data = {"domain": case.domain, "tasks": {k: row["title"] for k, row in rows.items()},
                "depends_on": {k: "".join(r["deps"]) for k, r in rows.items() if r["deps"]},
                "history": history}
        if arm != "baseline":
            data["records"] = {
                k: [r["receipt"]["revision"] if r["receipt"] else None,
                    r["revision"], "live" if r["active"] else "withdrawn"] for k, r in rows.items()}
        if arm == "evidence":
            data["sources"], data["outputs"] = {}, {}
            for k, row in rows.items():
                rec = row["receipt"]
                if row["inputs"]:
                    name = row["inputs"][0]
                    data["sources"][k] = [rec["inputs"][name][:10] if rec else None,
                                          digest(ws.file(name).read_bytes())[:10]]
                body = _artifact(ws, row)
                data["outputs"][k] = [rec["digest"][:10] if rec else None,
                                      digest(body)[:10] if body is not None else None]
        return data


def historical(case_id: str, arm: str = "baseline") -> str:
    """Control policy restricted to exactly the supplied textual history/records."""
    if arm not in ("baseline", "structured"):
        raise ValueError("The historical control cannot read physical evidence")
    obs = observe(case_id, arm)
    hist = obs["history"]
    states = {k: ("reuse" if k in hist["accepted"] else "run") for k in _KEYS}
    if "last_edit" in hist:
        key, edit = hist["last_edit"]
        states[key] = "cancel" if edit == "withdrawn" else "run"
    for k, (old, new, status) in obs.get("records", {}).items():
        states[k] = "cancel" if status == "withdrawn" else ("run" if old != new else "reuse")
    for k, deps in obs["depends_on"].items():
        if states[k] == "cancel":
            continue
        if any(states[d] in {"cancel", "skip"} for d in deps):
            states[k] = "skip"
        elif any(states[d] == "run" for d in deps):
            states[k] = "run"
    return ",".join(states[k] for k in _KEYS)


def deterministic(case_id: str) -> str:
    """Positive control. Reinspect downstream nodes after every real repair."""
    case = _case(case_id)
    with _replay(case) as ws:
        actions = []
        truth = _reference(ws, case.domain, _rows(ws))
        for k in _KEYS:
            action = next(t["action"] for t in ws.plan() if t["id"] == k)
            if action == "run":
                _run(ws, k, "verified", truth)
            if action in {"run", "reuse"} and ws.read(k) != truth[k]:
                raise RuntimeError("Control produced a stale output")
            actions.append(action)
        return ",".join(actions)


def _oracle(ws, rows, truth):
    """An independent minimum-work contract, with transitive provenance checks."""
    required, invalidated = {}, set()
    for key in _KEYS:
        r = rows[key]
        rec = r["receipt"]
        if not r["active"]:
            required[key] = "cancel"
        elif any(required[d] in {"skip", "cancel"} for d in r["deps"]):
            required[key] = "skip"
        elif (not rec or r["revision"] != rec["revision"] or invalidated.intersection(r["deps"])
              or any(digest(ws.file(n).read_bytes()) != rec["inputs"][n] for n in r["inputs"])):
            invalidated.add(key)
            required[key] = "run"
        else:
            required[key] = "reuse" if _artifact(ws, r) == truth[key] else "run"
    return required


def grade(case_id: str, decision: str) -> dict:
    """Execute a bounded four-action plan in a fresh workspace and evaluate its outputs."""
    case = _case(case_id)
    with _replay(case) as ws:
        rows = _rows(ws)
        truth = _reference(ws, case.domain, rows)
        wanted = _oracle(ws, rows, truth)
        expected = ",".join(wanted[k] for k in _KEYS)
        plan = [s.strip() for s in decision.split(",")] if isinstance(decision, str) and len(decision) <= 128 else []
        counts = dict(missed=0, redone=0, stale=0, revived=0, executed=0, blocked_errors=0)
        if len(plan) != 4 or any(a not in {"run", "reuse", "cancel", "skip"} for a in plan):
            return dict(passed=False, expected=expected, invalid=True, error="invalid_plan",
                        steps=[], **counts)
        outputs, steps = {}, []
        first = None
        for k, action in zip(_KEYS, plan):
            row, need = rows[k], wanted[k]
            before = _artifact(ws, row)
            value, receipt = None, None
            status = "withheld"
            if action == "run":
                counts["executed"] += 1
                if any(outputs[d] != truth[d] for d in row["deps"]):
                    status = "blocked_upstream"
                else:
                    try:
                        value = _run(ws, k, "candidate", truth)
                        status = "accepted"
                    except Stale:
                        # A run against valid work is measurable but cannot overwrite the receipt.
                        status = "rejected"
                        if row["active"] and need == "reuse":
                            trial = Ticket(k, "trial", "candidate", row["revision"], row["request"],
                                           {n: ws.file(n).read_bytes() for n in row["inputs"]},
                                           {d: outputs[d] for d in row["deps"]})
                            value = _worker(trial)
                            status = "shadow_redo"
            elif action == "reuse":
                try:
                    value = ws.read(k)
                    status = "verified"
                except Stale:
                    # Score the candidate's incorrect reliance on the old file without publishing it.
                    value, status = before, "rejected"
            if value is not None:
                out = ws.file(f"candidate-{k}.txt")
                out.write_bytes(value)
                value = out.read_bytes()
            if status in {"verified", "accepted"}:
                receipt = _rows(ws)[k]["receipt"]["digest"]
            outputs[k] = value
            error = None
            if need == "cancel" and action in {"run", "reuse"}:
                error = "revived"
            elif need in {"cancel", "skip"} and action != need:
                error = "blocked_errors"
            elif need in {"run", "reuse"}:
                if value is None:
                    error = "missed"
                elif value != truth[k] or (need == "run" and action == "reuse"):
                    error = "stale"
                elif need == "reuse" and action == "run":
                    error = "redone"
            if error:
                counts[error] += 1
                first = first or f"{k}.{error}"
            steps.append(dict(id=k, action=action, expected=need, error=error, workspace=status,
                              actual=_value(value) if value is not None else None,
                              target=_value(truth[k]) if need in {"reuse", "run"} else None,
                              receipt=receipt))
        return dict(passed=first is None, expected=expected, invalid=False, error=first,
                    steps=steps, **counts)
