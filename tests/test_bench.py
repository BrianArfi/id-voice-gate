# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`bench` arithmetic. Offline: the judge is fake_judge.py."""
import json
import unittest

from test_many import BAD, JUDGE, OK, CliBase

ROWS = [
    {"id": "caught", "text": BAD, "bad": ["ujung gunung es"]},
    {"id": "missed", "text": "Ini kalimat yang lolos dari juri palsu, gw cek lagi.", "bad": ["lolos"]},
    {"id": "fine", "text": OK, "bad": []},
    {"id": "alarm", "text": "Tiga langkah, udah. Gw kirim sore ini.", "bad": []},
]


class TestBench(CliBase):
    def bench(self, *args, env=None):
        self.put("set.jsonl", "".join(json.dumps(r) + "\n" for r in ROWS))
        return self.cli("bench", "--set", "set.jsonl", *(list(args) + list(JUDGE)), env=env)

    def test_counts(self):
        p = self.bench("--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual((r["texts"], r["bad"], r["natural"], r["caught"], r["false_alarms"]), (4, 2, 2, 1, 1))
        self.assertEqual((r["missed"], r["false_alarm_ids"], r["unavailable"]), (["missed"], ["alarm"], []))
        self.assertEqual(r["calls"], 1)

    def test_report_and_no_cache(self):
        self.bench()
        p = self.bench()
        self.assertIn("caught 1 of 2 translated texts", p.stdout)
        self.assertIn("false alarms 1 of 2 natural texts", p.stdout)
        self.assertIn("1 call, tokens not reported, cost not reported", p.stdout)

    def test_no_verdict_is_not_counted(self):
        p = self.bench("--json", env={"FAKE_JUDGE_FAIL": "1"})
        self.assertEqual(p.returncode, 2)
        r = json.loads(p.stdout)
        self.assertEqual((r["bad"], r["natural"], r["caught"]), (0, 0, 0))
        self.assertEqual(len(r["unavailable"]), 4)

    def test_rules_alone(self):
        p = self.cli("bench", "--json", "--lint-only")
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual((r["bad"], r["natural"], r["calls"], r["tokens_in"]), (24, 24, 0, 0))
        self.assertGreater(r["caught"], r["false_alarms"])
        self.assertIn("rules only, no judge", self.cli("bench", "--judge", "none").stdout)

    def test_shipped_set(self):
        p = self.cli("bench", "--json", *JUDGE)
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual((r["texts"], r["bad"] + r["natural"], r["skipped"]), (48, 48, []))


if __name__ == "__main__":
    unittest.main()
