from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from handoff_check import Rejected, Stale, Workspace
from handoff_check.bench import prepare, run_benchmark
from handoff_check.demo import calculate, execute, resume, seed, verify


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "task"

    def test_registration_is_topological(self):
        w = Workspace(self.path)
        for key in ("A", "B"):
            with self.assertRaises(ValueError):
                w.add(key, "invalid", {}, deps=[key])
        w.add("A", "new", {"text": "ok"})
        w.add("B", "follow", {}, deps=["A"])
        with self.assertRaises(ValueError):
            w.add("A", "duplicate", {}, deps=["B"])
        with self.assertRaises(Stale):
            w.claim("B", "worker")
        with self.assertRaises(ValueError):
            w.add("C", "outside", {}, inputs=["../escape"])
        self.assertEqual([t["id"] for t in w.plan()], ["A", "B"])

    def test_durable_cancellation_and_blocking(self):
        w = seed(self.path)
        w.cancel("A")
        other = Workspace(self.path)
        self.assertEqual([t["action"] for t in other.plan()], ["cancel", "reuse", "cancel", "skip"])
        for key in ("A", "D"):
            with self.assertRaises(Stale):
                other.read(key)
            with self.assertRaises(Stale):
                other.claim(key, "worker")
        with self.assertRaises(ValueError):
            w.revise("A", {"kind": "sales"})

    def test_replace_atomically_redirects_and_fences(self):
        w = seed(self.path, pending=True)
        old = w.claim("B", "original")
        w.replace("B", "F", "替代金额", {"kind": "revenue", "unit": "元"})
        with self.assertRaises(Stale):
            w.deliver(old, calculate(old), verify)
        new = Workspace(self.path)
        resume(new)
        views = {t["id"]: t for t in new.plan()}
        self.assertEqual(views["B"]["replaced_by"], "F")
        self.assertEqual(views["D"]["deps"], ["A", "F"])
        self.assertIn("1087.66 元", new.read("D").decode())

    def test_worker_cannot_resurrect_cancelled_task(self):
        w = seed(self.path, pending=True)
        old = w.claim("B", "previous")
        Workspace(self.path).cancel("B")
        with self.assertRaises(Stale):
            w.deliver(old, calculate(old), verify)

    def test_late_revision_and_late_input_change(self):
        w = seed(self.path, pending=True)
        ticket = w.claim("B", "old")
        w.revise("B", {"kind": "revenue", "unit": "元"})
        with self.assertRaises(Stale):
            w.deliver(ticket, calculate(ticket), verify)
        newer = w.claim("B", "next")
        w.file("ledger.json").write_bytes(b"[2000]")
        with self.assertRaises(Stale):
            w.deliver(newer, calculate(newer), verify)
        resume(w, take_over=True)
        self.assertIn("20.00 元", w.read("D").decode())

    def test_parent_changes_while_child_running(self):
        w = seed(self.path, pending=True)
        execute(w, "B", "worker")
        t = w.claim("D", "first")
        w.file("sales.json").write_bytes(b"[42]")
        with self.assertRaises(Stale):
            w.deliver(t, calculate(t), verify)
        resume(w, take_over=True)
        self.assertIn("42 件", w.read("D").decode())

    def test_independent_acceptance_rejects_bad_amount(self):
        w = seed(self.path, pending=True)
        t = w.claim("B", "first")
        with self.assertRaises(Rejected):
            w.deliver(t, b"0", verify)
        with self.assertRaises(Stale):
            w.read("B")
        w.deliver(t, calculate(t), verify)
        with self.assertRaises(Stale):
            w.deliver(t, calculate(t), verify)
        self.assertEqual(w.read("B").decode(), "确认收入 108766 分")

    def test_negative_fen_uses_sign_and_absolute_remainder(self):
        w = seed(self.path, pending=True)
        w.revise("B", {"kind": "revenue", "unit": "元"})
        for cents, expected in [(-1, "-0.01"), (-101, "-1.01"), (-99, "-0.99"),
                                (-200, "-2.00"), (0, "0.00"), (101, "1.01")]:
            with self.subTest(cents=cents):
                w.file("ledger.json").write_bytes(json.dumps([cents]).encode())
                resume(w)
                self.assertEqual(w.read("B").decode(), f"确认收入 {expected} 元")

    def test_concurrent_claims_and_explicit_takeover(self):
        w = seed(self.path, pending=True)

        def attempt(owner):
            try:
                return Workspace(self.path).claim("B", owner)
            except Stale:
                return None

        with ThreadPoolExecutor(max_workers=3) as pool:
            claims = [t for t in pool.map(attempt, ("one", "two", "three")) if t is not None]
        self.assertEqual(len(claims), 1)
        t = w.claim("B", "new", take_over=True)
        with self.assertRaises(Stale):
            w.deliver(claims[0], calculate(claims[0]), verify)
        w.deliver(t, calculate(t), verify)
        self.assertEqual(w.plan()[1]["receipt"]["owner"], "new")

    def test_missing_source_does_not_blindly_reuse(self):
        w = seed(self.path)
        w.file("sales.json").rename(w.file("old-sales.json"))
        self.assertEqual([v["action"] for v in w.plan()], ["skip", "reuse", "cancel", "skip"])
        with self.assertRaises(Stale):
            w.read("A")

    def test_restore_identical_content_does_not_rerun_report(self):
        w = prepare(self.path, "tampered")
        before = w.plan()[-1]["receipt"]
        with self.assertRaises(Stale):
            w.read("D")
        self.assertEqual([t["action"] for t, _ in resume(w)], ["run", "reuse", "cancel", "reuse"])
        self.assertEqual(before, w.plan()[-1]["receipt"])

    def test_two_processes_resume_without_losing_a_revision(self):
        def run(command, *extra, rc=0):
            p = subprocess.run([sys.executable, "-X", "utf8", "-m", "handoff_check", command,
                                str(self.path), *extra], text=True, encoding="utf-8", capture_output=True)
            self.assertEqual(p.returncode, rc, p.stderr)
            return p.stdout

        run("init", "--scenario", "source_changed")
        run("init", rc=2)
        run("revise", "--unit", "元")
        out = run("resume", "--owner", "runner-2")
        self.assertIn("180 件", out)
        self.assertIn("1087.66 元", out)
        before = json.loads(run("snapshot"))
        run("resume")
        self.assertEqual(before, json.loads(run("snapshot")))
        self.assertEqual(before["tasks"][-1]["receipt"]["owner"], "runner-2")


class ComparisonTests(unittest.TestCase):
    def test_benchmark_results_and_control(self):
        with tempfile.TemporaryDirectory() as root:
            data = run_benchmark(root)
            self.assertEqual(data, json.loads((Path(root) / "results.json").read_text(encoding="utf-8")))
            with self.assertRaises(ValueError):
                run_benchmark(root)
        rows = {(r["scenario"], r["strategy"]): r for r in data["results"]}
        self.assertEqual(len(rows), 36)
        self.assertTrue(all(r["passed"] for r in data["results"] if r["strategy"] == "evidence"))
        self.assertEqual(rows["source_changed", "structured"]["stale"], 2)
        self.assertEqual(rows["missing", "full"]["missed"], 1)
        self.assertEqual(rows["expanded", "summary"]["missed"], 1)
        self.assertEqual(rows["complete", "summary"]["redone"], 2)
        self.assertEqual(rows["pending", "summary"]["revived"], 1)
        self.assertEqual(rows["steady", "evidence"]["executed"], 0)
        for name in ("complete", "missing", "combined", "source_changed"):
            self.assertTrue(all(step["action"] == step["expected"]
                                for step in rows[name, "evidence"]["steps"]))


if __name__ == "__main__":
    unittest.main()
