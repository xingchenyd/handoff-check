"""Paired handoff replay. Baseline actions stay in disposable comparison folders."""
from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from .core import Ticket, Workspace, digest
from .demo import calculate, resume, seed

SCENARIOS = [
    ("source_changed", "源数据修订", "销量从 160 件调整至 180 件。只须重新核算销量和汇总报告。"),
    ("unit_changed", "收入单位变更", "用户将分改为元。销量应复用，已取消的附录不得重启。"),
    ("pending", "中断后换人", "A 已完成，B 尚未完成，C 已取消。新接手人要按新单位继续工作。"),
    ("missing", "交付文件丢失", "金额文件丢失。恢复原文件后若内容未变，汇总报告仍可复用。"),
    ("tampered", "交付物被改写", "销量文件被改为 999 件。修复后无需重跑未受影响的任务。"),
    ("expanded", "补充新任务", "用户先追加复核说明，随后调整金额单位。两项要求都需保留。"),
    ("combined", "来源与要求同时更新", "销量源数据和收入单位同时修改。复核结果，保留撤销记录。"),
    ("complete", "四项均已交付", "四项交付均有效。避免因为摘要遗漏早期完成记录而返工。"),
    ("steady", "无变化交接", "要求和文件均无变化，继续维持附录撤销状态。"),
]
STRATEGIES = [
    ("full", "完整历史"), ("summary", "朴素摘要"),
    ("structured", "结构化交接"), ("evidence", "证据重验"),
]


def prepare(directory, scenario):
    if scenario not in dict((k, t) for k, t, _ in SCENARIOS):
        raise ValueError("Unknown scenario")
    ws = seed(directory, pending=scenario == "pending", appendix=scenario == "complete")
    if scenario in {"source_changed", "combined"}:
        ws.file("sales.json").write_text("[120, 65, -5]", encoding="utf-8")
    if scenario == "expanded":
        ws.add("E", "补充复核说明", {"kind": "note"})
    if scenario in {"unit_changed", "pending", "expanded", "combined"}:
        ws.revise("B", {"kind": "revenue", "unit": "元"})
    if scenario in {"missing", "tampered"}:
        key = "B" if scenario == "missing" else "A"
        view = next(v for v in ws.plan() if v["id"] == key)
        path = ws.file(view["receipt"]["path"])
        if scenario == "missing":
            path.rename(ws.file("archived-B.txt"))
        else:
            path.write_text("净销量 999 件", encoding="utf-8")
    return ws


def _reference(ws, tasks):
    """Independent scoring from the current requirements and authoritative sources."""
    units = sum(json.loads(ws.file("sales.json").read_bytes()))
    cents = sum(json.loads(ws.file("ledger.json").read_bytes()))
    amount = f"{Decimal(cents) / 100:.2f} 元" if tasks["B"]["request"]["unit"] == "元" else f"{cents} 分"
    canonical = {"A": f"净销量 {units} 件", "B": f"确认收入 {amount}",
                 "C": "附录 · 收入均按已到账口径计算", "E": "复核说明 · 净销量已扣除退货"}
    canonical["D"] = "月度经营简报\n" + canonical["A"] + "\n" + canonical["B"]
    expected = {}
    for key, t in tasks.items():
        if not t["active"]:
            expected[key] = "cancel"
        else:
            r = t["receipt"]
            p = ws.file(r["path"]) if r else None
            expected[key] = ("reuse" if p and p.is_file() and p.read_bytes() == canonical[key].encode()
                             and r["revision"] == t["revision"] else "run")
    return canonical, expected


def _project(snapshot, strategy):
    """No scenario labels, oracle, content hashes or hidden fault flags reach the baselines."""
    if strategy == "structured":
        return {t["id"]: {**{k: t[k] for k in ("id", "title", "deps", "request", "active",
                                               "revision", "inputs")},
                           "done": t["receipt"] and t["receipt"]["revision"] == t["revision"]}
                for t in snapshot["tasks"]}

    events = snapshot["events"]
    if strategy == "summary":
        # Fixed lossy compressor: initial list, last user edit and last three successes.
        initial = [e for e in events if e["kind"] == "add"][:4]
        accepts = [e for e in events if e["kind"] == "accept"][-3:]
        edits = [e for e in events if e["kind"] in {"revise", "cancel", "add"} and e not in initial]
        keep = initial + accepts + edits[-1:]
        events = [e for e in events if e in keep]
    tasks = {}
    for event in events:
        key = event["id"]
        if event["kind"] == "add":
            tasks[key] = {**event["task"], "done": False}
        elif key in tasks:
            if event["kind"] == "accept":
                tasks[key]["done"] = True
            if event["kind"] == "cancel":
                tasks[key]["active"] = False
            if event["kind"] == "revise":
                tasks[key].update(request=event["request"], revision=event["revision"], done=False)
    return tasks


def _baseline(ws, snapshot, strategy):
    tasks = _project(snapshot, strategy)
    paths = {t["id"]: t["receipt"]["path"] for t in snapshot["tasks"] if t["receipt"]}
    results = {}
    comparison = ws.root / "comparison"
    comparison.mkdir()
    for key, t in tasks.items():
        value = None
        deps = [results[d] for d in t["deps"]]
        if not t["active"]:
            action, reason = "cancel", "交接记录保留撤销要求"
        elif t["done"] and not any(v[0] == "run" for v in deps):
            action, reason = "reuse", "沿用已有完成记录"
            p = ws.file(paths[key])
            if p.is_file():
                value = p.read_bytes()
        elif any(v[2] is None for v in deps):
            action, reason = "skip", "缺少上游结果"
        else:
            action, reason = "run", "上游重新执行" if t["done"] else "没有可用的完成记录"
            ticket = Ticket(key, "replay", "agent-2", t["revision"], t["request"],
                            {name: ws.file(name).read_bytes() for name in t["inputs"]},
                            {d: results[d][2] for d in t["deps"]})
            value = calculate(ticket)
        if value is not None:
            path = comparison / (key + ".txt")
            path.write_bytes(value)
            value = path.read_bytes()
        results[key] = (action, reason, value)
    return results


def _trial(path, scenario, strategy):
    ws = Workspace(path)
    snapshot = ws.snapshot()
    tasks = {t["id"]: t for t in snapshot["tasks"]}
    canonical, expected = _reference(ws, tasks)
    if strategy == "evidence":
        outcomes = {t["id"]: (t["action"], t["reason"], blob) for t, blob in resume(ws)}
    else:
        outcomes = _baseline(ws, snapshot, strategy)
    metrics = dict(missed=0, redone=0, stale=0, revived=0, executed=0)
    steps, first = [], None
    for key, t in tasks.items():
        action, reason, data = outcomes.get(key, ("skip", "摘要没有保留这项要求", None))
        wanted = expected[key]
        error = None
        metrics["executed"] += int(action == "run")
        if wanted == "cancel" and action in {"run", "reuse"}:
            metrics["revived"] += 1
            error = "已撤销的任务恢复执行"
        elif wanted != "cancel" and data is None:
            metrics["missed"] += 1
            error = "缺少必需交付物"
        elif wanted != "cancel" and data != canonical[key].encode():
            metrics["stale"] += 1
            error = "交付内容与当前要求不符"
        elif wanted == "reuse" and action == "run":
            metrics["redone"] += 1
            error = "重复执行了有效任务"
        if error and not first:
            first = f"{key} · {error}"
        steps.append(dict(id=key, title=t["title"], deps=t["deps"], revision=t["revision"],
                          action=action, expected=wanted, reason=reason, ok=error is None,
                          error=error, digest=digest(data) if data is not None else None,
                          content=data.decode() if data else None))
    return dict(scenario=scenario, strategy=strategy, passed=not first, first_error=first,
                steps=steps, report=(outcomes["D"][2] or b"").decode(), **metrics)


def run_benchmark(path=None):
    """Run all paired cases. Without a directory, clean up after returning JSON-ready data."""
    if path is None:
        with TemporaryDirectory(prefix="handoff-check-") as tmp:
            return run_benchmark(tmp)
    root = Path(path)
    if root.exists() and any(root.iterdir()):
        raise ValueError("Benchmark output must be an empty or new directory")
    results = []
    for scenario, _, _ in SCENARIOS:
        base = root / scenario / "initial"
        prepare(base, scenario)
        for strategy, _ in STRATEGIES:
            target = root / scenario / strategy
            copytree(base, target)
            results.append(_trial(target, scenario, strategy))
    summary = []
    for strategy, _ in STRATEGIES:
        rows = [r for r in results if r["strategy"] == strategy]
        counts = {k: sum(r[k] for r in rows) for k in ("missed", "redone", "stale", "revived", "executed")}
        summary.append(dict(strategy=strategy, passed=sum(r["passed"] for r in rows),
                            total=len(rows), **counts))
    payload = dict(version="0.2.0", scenarios=[dict(id=i, label=l, description=d) for i, l, d in SCENARIOS],
                   strategies=[dict(id=i, label=l) for i, l in STRATEGIES],
                   summary=summary, results=results)
    (root / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
