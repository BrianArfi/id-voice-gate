# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`doctor` and `init`. Offline: the judge is fake_judge.py, the claude CLI is a stub."""
import json
import os
import stat
import sys
import unittest

from test_many import JUDGE, CliBase

STUB = """import sys
if "--help" in sys.argv:
    print("Commands:\\n  auth  Manage authentication")
    sys.exit(0)
if sys.argv[1:] == ["auth", "status"]:
    print("someone@example.com")
    sys.exit({code})
sys.exit(9)
"""


class TestDoctor(CliBase):
    def stub(self, code):
        script = self.put("stub.py", STUB.format(code=code))
        if os.name == "nt":
            return self.put("claude.cmd", '@"%s" "%s" %%*\n' % (sys.executable, script))
        p = self.put("claude", '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, script))
        os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        return p

    def doctor(self, *args, env=None):
        p = self.cli("doctor", "--json", *args, env=env)
        return p, json.loads(p.stdout)

    def test_logged_in_and_not(self):
        for code, state, exit_code in ((0, "yes", 0), (1, "no", 2)):
            p, d = self.doctor("--judge", "claude-cli", env={"CLAUDE_BIN": self.stub(code)})
            self.assertEqual((d["logged_in"], p.returncode, d["call"]), (state, exit_code, None), p.stderr)
            self.assertNotIn("example.com", p.stdout + p.stderr)

    def test_no_call_without_the_flag(self):
        counter = os.path.join(self.tmp, "n")
        self.doctor(*JUDGE, env={"FAKE_JUDGE_COUNTER": counter})
        self.assertFalse(os.path.exists(counter))
        p, d = self.doctor("--call", *JUDGE, env={"FAKE_JUDGE_COUNTER": counter})
        self.assertEqual((p.returncode, d["call"]["ok"]), (0, True), p.stderr)
        with open(counter) as fh:
            self.assertEqual(fh.read(), "x")

    def test_failed_call_and_loaded_things(self):
        p, d = self.doctor("--call", *JUDGE, env={"FAKE_JUDGE_FAIL": "1"})
        self.assertEqual((p.returncode, d["call"]["ok"]), (2, False))
        self.assertGreater(d["rules"]["block"], 0)
        self.assertEqual(d["cache"]["entries"], 0)
        self.assertIn("formal", d["guides"])
        text = self.cli("doctor", *JUDGE).stdout
        self.assertLessEqual(len(text.splitlines()), 8)
        self.assertIn("test call: not run", text)


class TestInit(CliBase):
    def read(self, *parts):
        with open(os.path.join(self.work, *parts), "rb") as fh:
            return fh.read()

    def test_new_project(self):
        self.assertEqual(self.cli("init").returncode, 0)
        self.assertIn(b"    hooks:\n      - id: idgate-lint\n", self.read(".pre-commit-config.yaml"))
        self.assertFalse(os.path.exists(os.path.join(self.work, ".github")))
        p = self.cli("init", "--github-action")
        self.assertIn("already has", p.stdout)
        self.assertIn(b"idgate sweep --lint-only", self.read(".github", "workflows", "idgate.yml"))

    def test_existing_config_keeps_its_bytes(self):
        old = b"# mine\r\nrepos:\r\n- repo: local\r\n  hooks: []\r\nfail_fast: true\r\n"
        self.put(".pre-commit-config.yaml", old, raw=True)
        self.assertEqual(self.cli("init", "--site").returncode, 0)
        new = self.read(".pre-commit-config.yaml")
        head, tail = b"# mine\r\nrepos:\r\n", old[len(b"# mine\r\nrepos:\r\n"):]
        self.assertTrue(new.startswith(head + b"- repo: https://github.com/BrianArfi/id-voice-gate\r\n"))
        self.assertTrue(new.endswith(b"    - id: idgate-site\r\n" + tail))

    def test_unusual_config_is_not_touched(self):
        self.put(".pre-commit-config.yaml", "repos: []\n")
        p = self.cli("init")
        self.assertEqual(p.returncode, 2)
        self.assertIn("Paste this", p.stderr)
        self.assertEqual(self.read(".pre-commit-config.yaml"), b"repos: []\n")


if __name__ == "__main__":
    unittest.main()
