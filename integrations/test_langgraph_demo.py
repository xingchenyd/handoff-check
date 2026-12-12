"""Optional cross-process acceptance tests. Run with integrations/requirements.txt."""
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

if __package__:
    from .langgraph_demo import _child, run
else:
    from langgraph_demo import _child, run
from handoff_check import Stale, Workspace


class LangGraphHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            version("langgraph")
            version("langgraph-checkpoint-sqlite")
        except PackageNotFoundError:
            raise unittest.SkipTest("Optional suite needs integrations/requirements.txt")
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "交接 验收"
        cls.result = run(cls.root)

    def test_same_thread_and_deterministic_result(self):
        self.assertTrue((self.root / "checkpoints.sqlite3").is_file())
        expected = json.loads(Path(__file__).with_name("evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(self.result, expected)
        self.assertNotIn(str(self.root), str(self.result))

    def test_ledger_and_artifacts_after_second_worker(self):
        ws = Workspace(self.root / "workspace")
        accepted = [(e["id"], e["receipt"]["owner"]) for e in ws.snapshot()["events"]
                    if e["kind"] == "accept"]
        self.assertEqual(accepted, [("A", "agent-1"), ("B", "agent-1"), ("C", "agent-1"),
                                    ("D", "agent-1"), ("A", "agent-2"), ("D", "agent-2")])
        self.assertEqual(ws.read("D").decode(), "月度经营简报\n净销量 155 件\n确认收入 108766 分")
        with self.assertRaises(Stale):
            ws.read("C")

    def test_final_checkpoint_refuses_duplicate_resume(self):
        ws = Workspace(self.root / "workspace")
        before = ws.snapshot()
        with self.assertRaisesRegex(RuntimeError, "Expected a single pending review interrupt"):
            _child(self.root, "resume")
        self.assertEqual(ws.snapshot(), before)

    def test_existing_output_directory_is_not_overwritten(self):
        with self.assertRaises(FileExistsError):
            run(self.root)


if __name__ == "__main__":
    unittest.main()
