"""A tiny, deterministic monthly operations report. All amounts are synthetic."""
from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path

from .core import Ticket, Workspace


def _encode(rows):
    return json.dumps(rows, ensure_ascii=False).encode()


def _money(cents, unit):
    if unit == "分":
        return f"确认收入 {cents} 分"
    if unit == "元":
        whole, part = divmod(abs(cents), 100)
        sign = "-" if cents < 0 else ""
        return f"确认收入 {sign}{whole}.{part:02d} 元"
    raise ValueError("Invalid currency unit")


def calculate(ticket: Ticket) -> bytes:
    """Reference worker. A second process can implement this interface."""
    kind = ticket.request["kind"]
    if kind == "sales":
        units = sum(json.loads(ticket.inputs["sales.json"]))
        text = f"净销量 {units} 件"
    elif kind == "revenue":
        cents = sum(json.loads(ticket.inputs["ledger.json"]))
        text = _money(cents, ticket.request["unit"])
    elif kind == "report":
        a, b = (p.decode() for p in ticket.dependencies.values())
        text = f"月度经营简报\n{a}\n{b}"
    elif kind == "appendix":
        text = "附录 · 收入均按已到账口径计算"
    elif kind == "note":
        text = "复核说明 · 净销量已扣除退货"
    else:
        raise ValueError(f"Unknown demo requirement {kind}")
    return text.encode()


def verify(ticket: Ticket, data: bytes) -> bool:
    """Check the bytes without using the worker function."""
    try:
        value = data.decode("utf-8")
        match ticket.request["kind"]:
            case "sales":
                rows = json.loads(ticket.inputs["sales.json"])
                return value == "净销量 %d 件" % sum(rows)
            case "revenue":
                total = sum(json.loads(ticket.inputs["ledger.json"]))
                if ticket.request["unit"] == "元":
                    return value == f"确认收入 {Decimal(total) / 100:.2f} 元"
                return ticket.request["unit"] == "分" and value == f"确认收入 {total} 分"
            case "report":
                return (len(ticket.dependencies) == 2 and
                        data == b"\n".join(["月度经营简报".encode(), *ticket.dependencies.values()]))
            case "appendix":
                return value == "附录 · 收入均按已到账口径计算"
            case "note":
                return value == "复核说明 · 净销量已扣除退货"
    except (UnicodeError, KeyError, ValueError):
        return False
    return False


def execute(ws, key, owner, *, take_over=False):
    ticket = ws.claim(key, owner, take_over=take_over)
    return ws.deliver(ticket, calculate(ticket), verify)


def seed(root, *, pending=False, appendix=False):
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise ValueError("Choose an empty directory for the demo")
    ws = Workspace(root)
    ws.file("sales.json").write_bytes(_encode([120, 45, -5]))
    ws.file("ledger.json").write_bytes(_encode([80000, 30000, -1234]))
    ws.add("A", "核算销量", {"kind": "sales"}, inputs=["sales.json"])
    ws.add("B", "核算金额", {"kind": "revenue", "unit": "分"}, inputs=["ledger.json"])
    ws.add("C", "口径附录", {"kind": "appendix"})
    ws.add("D", "汇总报告", {"kind": "report"}, deps=["A", "B"])
    execute(ws, "A", "agent-1")
    if not pending:
        execute(ws, "B", "agent-1")
    if appendix:
        execute(ws, "C", "agent-1")
    else:
        ws.cancel("C")
    if not pending:
        execute(ws, "D", "agent-1")
    return ws


def resume(ws, owner="agent-2", *, take_over=False):
    """Replan after each accepted artifact. An unchanged repair can spare its children."""
    outcome = []
    for item in ws.plan():
        key = item["id"]
        view = next(v for v in ws.plan() if v["id"] == key)
        if view["action"] == "run":
            execute(ws, key, owner, take_over=take_over)
        outcome.append((view, ws.read(key) if view["action"] in ("run", "reuse") else None))
    return outcome
