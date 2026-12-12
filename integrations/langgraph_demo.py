"""Cross-process handoff using a real LangGraph SQLite checkpoint and task ledger."""
from __future__ import annotations

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handoff_check import Stale, Workspace
from handoff_check.demo import resume, seed


THREAD = "monthly-review"
CONFIG = {"configurable": {"thread_id": THREAD}}


class Review(TypedDict, total=False):
    period: str
    initial_report: str
    initial_digests: dict[str, str]
    decision: str
    actions: dict[str, str]
    final_report: str


def _require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def _worker(root: Path, stage: str) -> dict:
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt

    task_root = root / "workspace"
    checkpoint = root / "checkpoints.sqlite3"

    def prepare(state: Review):
        ws = seed(task_root, appendix=True)
        return {
            "initial_report": ws.read("D").decode(),
            "initial_digests": {v["id"]: v["digest"] for v in ws.plan()},
        }

    def review(state: Review):
        # The interrupted node runs again. Keep all writes in adjacent nodes.
        answer = interrupt({"period": state["period"], "draft": state["initial_report"]})
        _require(answer == "replan", "Expected the handoff decision")
        return {"decision": answer}

    def reconcile(state: Review):
        _require(state["decision"] == "replan", "No handoff decision")
        ws = Workspace(task_root)
        outcome = resume(ws, owner="agent-2")
        return {"actions": {v["id"]: v["action"] for v, _ in outcome},
                "final_report": ws.read("D").decode()}

    graph = StateGraph(Review)
    graph.add_node("prepare", prepare)
    graph.add_node("review", review)
    graph.add_node("reconcile", reconcile)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "review")
    graph.add_edge("review", "reconcile")
    graph.add_edge("reconcile", END)

    if stage == "resume":
        _require(checkpoint.is_file(), "No SQLite checkpoint to resume")
    with SqliteSaver.from_conn_string(str(checkpoint)) as saver:
        app = graph.compile(checkpointer=saver)
        if stage == "pause":
            app.invoke({"period": "demo-month"}, CONFIG)
        saved = app.get_state(CONFIG)
        _require(saved.next == ("review",) and len(saved.interrupts) == 1,
                 "Expected a single pending review interrupt")
        _require(saved.interrupts[0].value["draft"] == saved.values["initial_report"],
                 "Interrupted draft differs from saved state")
        result = {"pid": os.getpid(), "pending": list(saved.next),
                  "checkpoint": saved.config["configurable"]["checkpoint_id"]}
        if stage == "resume":
            app.invoke(Command(resume="replan"), CONFIG)
            saved = app.get_state(CONFIG)
            _require(not saved.next and not saved.interrupts, "Graph did not finish")
        return {**result, "state": saved.values, "next": list(saved.next)}


def _child(root: Path, stage: str) -> dict:
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
         "--worker", stage, "--workdir", str(root)],
        env=dict(os.environ, LANGCHAIN_TRACING="false", LANGSMITH_TRACING="false",
                 LANGCHAIN_TRACING_V2="false"),
        capture_output=True, text=True, encoding="utf-8", timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or f"Worker exited {proc.returncode}")
    return json.loads(proc.stdout)


def _exercise(root: Path) -> dict:
    # Wait until worker 1 has exited, closing its in-memory graph and SQLite handles.
    before = _child(root, "pause")
    ws = Workspace(root / "workspace")
    prior = {v["id"]: v["receipt"] for v in ws.plan()}
    _require(before["state"]["initial_digests"] == {k: v["digest"] for k, v in prior.items()},
             "Checkpoint does not match accepted work")
    ws.cancel("C")
    ws.file("sales.json").write_text("[120, 45, -10]", encoding="utf-8")
    invalidated = []
    for key in prior:
        try:
            ws.read(key)
        except Stale:
            invalidated.append(key)
    _require(set(invalidated) == {"A", "C", "D"}, "Wrong pre-resume invalidations")
    n = len(ws.snapshot()["events"])
    after = _child(root, "resume")
    _require(before["pid"] != after["pid"], "Expected two worker processes")
    _require(before["checkpoint"] == after["checkpoint"], "Resumed a different checkpoint")
    actual = after["state"]["actions"]
    _require(actual == {"A": "run", "B": "reuse", "C": "cancel", "D": "run"},
             f"Unexpected actions {actual}")
    snapshot = ws.snapshot()
    now = {v["id"]: v for v in snapshot["tasks"]}
    accepted = [e["id"] for e in snapshot["events"][n:] if e["kind"] == "accept"]
    _require(accepted == ["A", "D"], "Unexpected accepted writes after handoff")
    _require(now["B"]["receipt"] == prior["B"], "B was replaced")
    _require(now["C"]["action"] == "cancel" and not now["C"]["active"], "C was revived")
    _require(all(now[k]["receipt"]["owner"] == "agent-2" for k in accepted),
             "Wrong owner after handoff")
    report = ws.read("D").decode()
    _require(report == after["state"]["final_report"] == "月度经营简报\n净销量 155 件\n确认收入 108766 分",
             "Report does not match independently calculated totals")
    return {
        "langgraph": version("langgraph"),
        "langgraph_checkpoint_sqlite": version("langgraph-checkpoint-sqlite"),
        "thread_id": THREAD, "model_calls": 0, "separate_workers": True,
        "checkpoint_matched": True, "pause_next": before["next"], "finish_next": after["next"],
        "changes": {"cancelled": ["C"], "sales": [120, 45, -10]},
        "invalidated": sorted(invalidated), "actions": actual, "accepted_after_resume": accepted,
        "retained_B_receipt": True,
        "owners": {k: v["receipt"]["owner"] for k, v in now.items() if v["active"]},
        "initial_report": before["state"]["initial_report"], "final_report": report,
    }


def run(workdir: Path | None = None) -> dict:
    if workdir is not None:
        workdir = Path(workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=False)
        return _exercise(workdir)
    with tempfile.TemporaryDirectory(prefix="handoff-lg-") as tmp:
        return _exercise(Path(tmp))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, help="Persist artifacts in a new directory")
    parser.add_argument("--worker", choices=["pause", "resume"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker and args.workdir is None:
        parser.error("Internal worker requires --workdir")
    result = _worker(args.workdir, args.worker) if args.worker else run(args.workdir)
    print(json.dumps(result, indent=2, ensure_ascii=False))
