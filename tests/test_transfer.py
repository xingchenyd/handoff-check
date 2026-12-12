import json
import unittest

from handoff_check.transfer import cases, deterministic, grade, historical, observe


class TransferTests(unittest.TestCase):
    def test_catalog_and_observation_projection(self):
        catalog = cases()
        self.assertEqual(len({r["id"] for r in catalog}), 12)
        for domain in ("warehouse", "conference"):
            self.assertEqual(sum(r["domain"] == domain for r in catalog), 6)
        for row in catalog:
            self.assertEqual(set(row), {"domain", "id", "label"})
            key = row["id"]
            baseline, structured, evidence = (
                observe(key, arm) for arm in ("baseline", "structured", "evidence")
            )
            self.assertEqual(set(baseline), {"domain", "tasks", "depends_on", "history"})
            self.assertEqual({**baseline, "records": structured["records"]}, structured)
            self.assertEqual({**structured, "sources": evidence["sources"],
                              "outputs": evidence["outputs"]}, evidence)
            self.assertEqual(len(evidence["tasks"]), 4)
            text = json.dumps(evidence)
            self.assertLess(len(text), 650)
            for hidden in (key, "expected", "reason", "scenario", "action", "ticket", "owner", "token"):
                self.assertNotIn(hidden, text)

    def test_hidden_changes_share_history(self):
        for keys in (["wh_01", "wh_03", "wh_04"], ["cf_01", "cf_02", "cf_03"]):
            for arm in ("baseline", "structured"):
                self.assertEqual(len({json.dumps(observe(k, arm)) for k in keys}), 1)
            self.assertEqual(len({json.dumps(observe(k, "evidence")) for k in keys}), 3)
            self.assertEqual(len({deterministic(k) for k in keys}), 3)

    def test_workspace_control_is_independently_accepted(self):
        for case in cases():
            with self.subTest(case=case["id"]):
                plan = deterministic(case["id"])
                answer = grade(case["id"], plan)
                self.assertTrue(answer["passed"], answer)
                self.assertEqual(plan, answer["expected"])
                self.assertEqual(len(answer["steps"]), 4)
                for step in answer["steps"]:
                    if step["action"] in {"run", "reuse"}:
                        self.assertEqual(len(step["receipt"]), 64)
                        self.assertEqual(step["actual"], step["target"])
                        self.assertIn(step["workspace"], {"accepted", "verified"})
                    else:
                        self.assertIsNone(step["receipt"])

    def test_business_outputs_and_dynamic_dependency_repair(self):
        purchase = grade("wh_03", "run,reuse,reuse,run")
        self.assertTrue(purchase["passed"])
        self.assertEqual(purchase["steps"][-1]["actual"], {"cartons": 7})
        self.assertTrue(grade("wh_04", "reuse,run,reuse,reuse")["passed"])
        calendar = grade("cf_01", "run,run,reuse,run")
        self.assertEqual(calendar["steps"][-1]["actual"], "10:30-11:30 East")
        self.assertTrue(grade("cf_02", "reuse,run,reuse,reuse")["passed"])
        self.assertTrue(grade("cf_04", "cancel,skip,reuse,skip")["passed"])
        self.assertTrue(grade("cf_06", "run,run,cancel,skip")["passed"])

    def test_bad_outputs_cannot_silently_pass(self):
        for decision in ("", None, [], {}, 45, "reuse", "run,reuse,noop,run",
                         "run,reuse,reuse,run,skip", "x" * 999, "run,reuse,skip,run."):
            answer = grade("wh_01", decision)
            self.assertFalse(answer["passed"])
            self.assertTrue(answer["invalid"])
            self.assertEqual(answer["error"], "invalid_plan")
            self.assertEqual(answer["steps"], [])
        self.assertTrue(grade("wh_01", "reuse, reuse, reuse, reuse")["passed"])

    def test_error_accounting_and_side_effect_isolation(self):
        reuse = "reuse,reuse,reuse,reuse"
        self.assertEqual(grade("wh_01", "run,reuse,reuse,reuse")["redone"], 1)
        self.assertEqual(grade("wh_02", reuse)["revived"], 1)
        self.assertEqual(grade("wh_04", reuse)["missed"], 1)
        old = observe("cf_01", "evidence")
        self.assertEqual(grade("cf_01", reuse)["stale"], 3)
        self.assertEqual(grade("cf_04", reuse)["blocked_errors"], 2)
        self.assertTrue(grade("cf_01", deterministic("cf_01"))["passed"])
        self.assertEqual(old, observe("cf_01", "evidence"))
        self.assertEqual(grade("cf_01", reuse)["stale"], 3)

    def test_historical_limitations_and_validation(self):
        self.assertEqual(historical("wh_01"), historical("wh_03"))
        self.assertEqual(grade("wh_05", historical("wh_05"))["revived"], 1)
        self.assertTrue(grade("wh_05", historical("wh_05", "structured"))["passed"])
        self.assertEqual(historical("cf_04", "structured"), "cancel,skip,reuse,skip")
        self.assertEqual(historical("cf_05"), "reuse,run,reuse,run")
        self.assertEqual(historical("cf_05", "structured"), "reuse,run,reuse,cancel")
        with self.assertRaises(ValueError):
            observe("wh_01", "oracle")
        with self.assertRaises(ValueError):
            historical("cf_01", "evidence")
        with self.assertRaises(ValueError):
            deterministic("does-not-exist")


if __name__ == "__main__":
    unittest.main()
