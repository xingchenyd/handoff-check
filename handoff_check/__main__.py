"""Local CLI. Use 'python -m handoff_check --help' for the available commands."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sqlite3

from .bench import SCENARIOS, prepare, run_benchmark
from .core import Stale, Workspace
from .demo import resume


def _show(items):
    labels = {"run": "执行", "reuse": "复用", "cancel": "撤销", "skip": "阻塞"}
    for row in items:
        print(f"{row['id']}  {row['title']}  v{row['revision']}  "
              f"{labels[row['action']]}  {row['reason']}")


def _run(args):
    if args.command == "bench":
        data = run_benchmark(args.out)
        labels = {r["id"]: r["label"] for r in data["strategies"]}
        print("策略 / 通过场景 / 漏办 / 重做 / 过期 / 撤销复活 / 执行任务数")
        for item in data["summary"]:
            print(labels[item["strategy"]], f"{item['passed']}/{item['total']}",
                  *(item[field] for field in ("missed", "redone", "stale", "revived", "executed")),
                  sep="  ")
        if args.out:
            print((args.out / "results.json").resolve())
        return 0 if all(r["passed"] for r in data["results"] if r["strategy"] == "evidence") else 1
    if args.command == "init":
        ws = prepare(args.root, args.scenario)
        print("已保存上一位执行者的工作区", ws.root)
    else:
        if not (args.root / "ledger.sqlite3").is_file():
            raise ValueError("工作区不存在，请先运行 init")
        ws = Workspace(args.root)
    if args.command == "snapshot":
        print(json.dumps(ws.snapshot(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "cancel":
        ws.cancel(args.id)
    if args.command == "revise":
        ws.revise("B", {"kind": "revenue", "unit": args.unit})
    if args.command == "resume":
        history = resume(ws, args.owner, take_over=args.take_over)
        _show(row for row, _ in history)
        rows = ws.plan()
        if any(row["action"] in ("run", "skip") for row in rows):
            print("仍有任务未验收，请核对依赖和输入文件")
            return 2
        if any(row["id"] == "D" and row["active"] for row in rows):
            print(ws.read("D").decode("utf-8"))
        return 0
    _show(ws.plan())
    return 0


def main():
    parser = ArgumentParser(description="Handoff Check · 本地任务交接与交付验收")
    commands = parser.add_subparsers(dest="command", required=True)
    bench = commands.add_parser("bench", help="重放九种交接场景，每种四个策略")
    bench.add_argument("--out", type=Path, help="保留结果、数据库及交付物的新目录")
    for command, desc in [
        ("init", "新建演示工作区，注入交接时的变化"),
        ("plan", "查看复用、重算和撤销计划"),
        ("snapshot", "输出完整 JSON 交接记录"),
        ("resume", "继续执行演示中的报告任务"),
        ("cancel", "撤销指定任务"),
        ("revise", "更新演示中 B 的金额单位"),
    ]:
        cmd = commands.add_parser(command, help=desc)
        cmd.add_argument("root", type=Path)
        if command == "init":
            cmd.add_argument("--scenario", choices=[v[0] for v in SCENARIOS], default="source_changed")
        if command == "resume":
            cmd.add_argument("--owner", default="agent-2")
            cmd.add_argument("--take-over", action="store_true", help="允许替换仍在运行的执行者")
        if command == "cancel":
            cmd.add_argument("id")
        if command == "revise":
            cmd.add_argument("--unit", choices=["元", "分"], required=True)
    try:
        return _run(parser.parse_args())
    except (KeyError, Stale, ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
