"""Durable, single-machine task registry. Persist decisions, not conversation text."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Callable
from uuid import uuid4


class Stale(RuntimeError):
    """A worker no longer owns the precise version it started with."""


class Rejected(ValueError):
    """The supplied artifact did not pass the caller's acceptance check."""


def digest(blob: bytes) -> str:
    return sha256(blob).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class Ticket:
    id: str
    token: str
    owner: str
    revision: int
    request: dict
    inputs: dict[str, bytes]
    dependencies: dict[str, bytes]


class Workspace:
    """One DAG per directory. No process-local state is required for recovery."""

    def __init__(self, path):
        self.root = Path(path).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "ledger.sqlite3"
        with self._transaction() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS graph (id INTEGER PRIMARY KEY, body TEXT)")
            conn.execute("INSERT OR IGNORE INTO graph VALUES(1, '[]')")
            conn.execute("CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, body TEXT)")

    @contextmanager
    def _transaction(self):
        conn = sqlite3.connect(self.db, timeout=10)
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _load(conn):
        rows = json.loads(conn.execute("SELECT body FROM graph WHERE id=1").fetchone()[0])
        return {row["id"]: row for row in rows}

    @staticmethod
    def _save(conn, tasks, kind, key, **extra):
        conn.execute("UPDATE graph SET body=? WHERE id=1", (_json(list(tasks.values())),))
        event = dict(kind=kind, id=key, revision=tasks[key]["revision"], **extra)
        conn.execute("INSERT INTO events(body) VALUES(?)", (_json(event),))

    def file(self, name: str) -> Path:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or path.drive or not path.parts:
            raise ValueError("Expected a workspace-relative file name")
        result = (self.root / path).resolve()
        if not result.is_relative_to(self.root) or result == self.db:
            raise ValueError("Invalid workspace path")
        return result

    def _new(self, tasks, key, title, request, inputs, deps):
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", key) or key in tasks:
            raise ValueError("Expected a unique task identifier")
        if not isinstance(request, dict):
            raise TypeError("request must be a JSON object")
        inputs, deps = list(inputs), list(deps)
        for filename in inputs:
            self.file(filename)
        if any(d not in tasks or not tasks[d]["active"] for d in deps):
            raise ValueError("Dependencies must already exist and be active")
        if len(set(deps)) != len(deps) or len(set(inputs)) != len(inputs):
            raise ValueError("Repeated input or dependency")
        tasks[key] = dict(id=key, title=title, request=request, revision=1, active=True,
                          inputs=inputs, deps=deps, receipt=None, worker=None, replaced_by=None)

    def add(self, key, title, request, *, inputs=(), deps=()):
        with self._transaction() as conn:
            tasks = self._load(conn)
            self._new(tasks, key, title, request, inputs, deps)
            self._save(conn, tasks, "add", key, task=tasks[key])

    @staticmethod
    def _retire(task, new_id=None):
        if not task["active"]:
            raise ValueError("Task is already retired")
        task.update(revision=task["revision"] + 1, active=False, worker=None, replaced_by=new_id)

    def cancel(self, key):
        """Downstream tasks remain blocked until explicitly resolved."""
        with self._transaction() as conn:
            tasks = self._load(conn)
            self._retire(tasks[key])
            self._save(conn, tasks, "cancel", key)

    def revise(self, key, request):
        if not isinstance(request, dict):
            raise TypeError("request must be a JSON object")
        with self._transaction() as conn:
            tasks = self._load(conn)
            task = tasks[key]
            if not task["active"]:
                raise ValueError("A retired task cannot be revised")
            task.update(request=request, revision=task["revision"] + 1, worker=None)
            self._save(conn, tasks, "revise", key, request=request)

    def replace(self, key, new_id, title, request):
        """Atomically retire a requirement and reconnect its direct dependants."""
        with self._transaction() as conn:
            tasks = self._load(conn)
            old = tasks[key]
            self._new(tasks, new_id, title, request, old["inputs"], old["deps"])
            self._retire(old, new_id)
            self._save(conn, tasks, "replace", key, new_id=new_id)
            self._save(conn, tasks, "add", new_id, task=tasks[new_id])
            for task in tasks.values():
                if task["active"] and key in task["deps"]:
                    task["deps"] = [new_id if d == key else d for d in task["deps"]]
                    task.update(revision=task["revision"] + 1, worker=None)
                    self._save(conn, tasks, "redirect", task["id"], deps=task["deps"])

    def _inspect(self, tasks):
        views = {}
        payloads = {}

        def visit(key):
            if key in views:
                return views[key]
            task = tasks[key]
            deps = {d: visit(d) for d in task["deps"]}
            raw, input_hashes = {}, {}
            for name in task["inputs"]:
                try:
                    raw[name] = self.file(name).read_bytes()
                    input_hashes[name] = digest(raw[name])
                except FileNotFoundError:
                    input_hashes[name] = None
            blob = None
            rec = task["receipt"]
            if rec is not None:
                try:
                    blob = self.file(rec["path"]).read_bytes()
                except FileNotFoundError:
                    pass
            actual = digest(blob) if blob is not None else None
            upstream = {d: {"digest": v["digest"], "signature": v["signature"]}
                        for d, v in deps.items()}
            context = {"revision": task["revision"], "request": task["request"],
                       "inputs": input_hashes, "upstream": upstream}
            signature = digest(_json(context).encode())
            if not task["active"]:
                action, reason = "cancel", ("已替换为 " + task["replaced_by"]
                                             if task["replaced_by"] else "用户已撤销")
            elif None in input_hashes.values():
                action, reason = "skip", "缺少输入文件"
            elif any(v["action"] in {"cancel", "skip"} for v in deps.values()):
                action, reason = "skip", "必要依赖已撤销或被阻塞"
            elif any(v["action"] == "run" for v in deps.values()):
                action, reason = "run", "等待上游重新验收后再判定"
            elif not rec:
                action, reason = "run", "尚未交付"
            elif task["revision"] != rec["revision"]:
                action, reason = "run", "用户要求已更新"
            elif rec["inputs"] != input_hashes:
                action, reason = "run", "输入文件已修订"
            elif rec["signature"] != signature:
                action, reason = "run", "依赖版本或内容已变化"
            elif actual is None:
                action, reason = "run", "交付文件缺失"
            elif actual != rec["digest"]:
                action, reason = "run", "交付文件与验收摘要不符"
            else:
                action, reason = "reuse", "版本、依赖与文件摘要一致"
            payloads[key] = (raw, blob)
            views[key] = {**task, "action": action, "reason": reason,
                          "digest": actual, "signature": signature, "source_hashes": input_hashes}
            return views[key]

        for key in tasks:
            visit(key)
        return views, payloads

    def snapshot(self):
        with self._transaction() as conn:
            events = [json.loads(r[0]) for r in conn.execute("SELECT body FROM events ORDER BY seq")]
            views, _ = self._inspect(self._load(conn))
            return {"format": 1, "tasks": list(views.values()), "events": events}

    def plan(self):
        return self.snapshot()["tasks"]

    @staticmethod
    def _ticket(view, payloads):
        worker = view["worker"]
        return Ticket(view["id"], worker["token"], worker["owner"], view["revision"],
                      view["request"], payloads[view["id"]][0],
                      {d: payloads[d][1] for d in view["deps"]})

    def claim(self, key, owner, *, take_over=False):
        with self._transaction() as conn:
            tasks = self._load(conn)
            views, payloads = self._inspect(tasks)
            view = views[key]
            if view["action"] != "run" or any(views[d]["action"] != "reuse" for d in view["deps"]):
                raise Stale("Task is not ready for execution")
            if view["worker"] and not take_over:
                raise Stale("Already claimed. Explicitly request a takeover to fence the old worker.")
            worker = {"owner": owner, "token": uuid4().hex, "signature": view["signature"],
                      "previous_digest": view["digest"]}
            tasks[key]["worker"] = worker
            self._save(conn, tasks, "claim", key, owner=owner, token=worker["token"])
            return self._ticket({**view, "worker": worker}, payloads)

    def _fresh(self, key, token, tasks):
        views, payloads = self._inspect(tasks)
        view = views[key]
        worker = view["worker"]
        if (not worker or worker["token"] != token or worker["signature"] != view["signature"]
                or worker["previous_digest"] != view["digest"]
                or view["action"] != "run" or any(views[d]["action"] != "reuse" for d in view["deps"])):
            raise Stale("Owner, request, sources or dependencies changed during execution")
        return view, self._ticket(view, payloads)

    def deliver(self, ticket: Ticket, data: bytes, validate: Callable[[Ticket, bytes], bool]):
        """The validator gets a fresh snapshot. Only accepted blobs receive a receipt."""
        key = ticket.id
        with self._transaction() as conn:
            tasks = self._load(conn)
            view, current = self._fresh(key, ticket.token, tasks)
            if not isinstance(data, bytes) or validate(current, data) is not True:
                raise Rejected("Independent acceptance check failed")
            self._fresh(key, ticket.token, tasks)
            path = f"artifacts/{key}-{ticket.token}.txt"
            target = self.file(path)
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as handle:
                handle.write(data)
            receipt = dict(path=path, digest=digest(data), revision=view["revision"],
                           signature=view["signature"], inputs=view["source_hashes"],
                           owner=current.owner, deps={d: tasks[d]["receipt"]["digest"]
                                                      for d in view["deps"]})
            if digest(target.read_bytes()) != receipt["digest"]:
                raise Stale("Output changed while being delivered")
            self._fresh(key, ticket.token, tasks)
            tasks[key].update(receipt=receipt, worker=None)
            self._save(conn, tasks, "accept", key, receipt=receipt)
            return receipt

    def read(self, key):
        """Only return an output if the entire dependency chain is still valid."""
        with self._transaction() as conn:
            views, payloads = self._inspect(self._load(conn))
            if views[key]["action"] != "reuse":
                raise Stale("Output is missing, invalid or retired")
            return payloads[key][1]
