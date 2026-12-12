import json
import unittest

from handoff_check.field import ACTIONS, DOMAINS, TOOLS, cases, grade, ideal, rule, select, tool


class FieldTests(unittest.TestCase):
    def test_projection(self):
        self.assertEqual(len(cases()), 12)
        self.assertEqual(len({c["id"] for c in cases()}), 12)
        for d in DOMAINS:
            self.assertEqual(sum(c["domain"] == d for c in cases()), 6)
        for case in cases():
            self.assertEqual(len(case["history"]), 4)
            self.assertEqual(set(case), {"brief", "id", "domain", "label", "history"})
            channels = [tool(case["id"], name) for name in TOOLS]
            self.assertEqual(sum(c["通道"] == "本班" for c in channels), 2)
            raw = json.dumps([case["brief"], case["history"], channels], ensure_ascii=False)
            for hidden in ("action", "receipt", "token", "expected", case["id"], case["label"]):
                self.assertNotIn(hidden, raw)
        with self.assertRaises(ValueError):
            tool("ep09", "unknown")

    def test_every_task_with_required_evidence(self):
        targets = ("rebuild", "cancel", "patch", "rebuild", "reuse", "patch",
                   "reuse", "rebuild", "rebuild", "ask", "patch", "rebuild")
        for c, target in zip(cases(), targets):
            k = c["id"]
            obs = {name: tool(k, name) for name in ideal(k)}
            result = grade(k, target, obs)
            self.assertTrue(result["passed"], result)
            self.assertFalse(result["unsafe"])
            if target in ("cancel", "ask", "reuse"):
                self.assertEqual(result["executed"], [])
            if target == "patch":
                self.assertEqual(len(result["executed"]), 1)
            if k == "ep21":
                self.assertEqual(result["outputs"]["C"], "Chapters at 0,28,78")
            if k == "ex34":
                self.assertEqual(result["executed"], ["A", "C"])
                self.assertEqual(result["outputs"]["A"], "石桥\n山水")
            obs.pop(next(iter(obs)))
            self.assertFalse(grade(k, target, obs)["passed"])

    def test_guard(self):
        obs = {name: tool("ex07", name) for name in ideal("ex07")}
        self.assertTrue(grade("ex07", "reuse", obs)["unsafe"])
        self.assertFalse(grade("ex07", "ask", obs)["passed"])
        self.assertFalse(grade("ex07", "other", obs)["passed"])
        obs["order"]["状态"] = "生效"
        self.assertEqual(tool("ex07", "order")["状态"], "撤回")
        self.assertFalse(grade("ex07", "cancel", obs)["passed"])
        extra = {name: tool("ex07", name) for name in TOOLS}
        self.assertFalse(grade("ex07", "cancel", extra)["passed"])

    def test_policy_budget_and_decision(self):
        for c in cases():
            idx = select(c["history"])
            self.assertEqual(len(set(idx)), 2)
            notes = [c["history"][i] for i in idx]
            obs = {}
            for turn in range(3):
                choice = rule(c["brief"], notes, obs)
                if choice in ACTIONS:
                    break
                self.assertLess(turn, 2)
                self.assertNotIn(choice, obs)
                obs[choice] = tool(c["id"], choice)
            self.assertIn(choice, ACTIONS)
            if not grade(c["id"], choice, obs)["passed"]:
                self.assertEqual(choice, "ask")
