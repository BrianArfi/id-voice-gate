# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`check` on many files, globs and JSON lines. Offline: the judge is fake_judge.py."""
import json
import os
import subprocess
import sys
import unittest

from test_idgate import FAKE_CMD, SCRIPTS, Base

BAD = "Ini baru ujung gunung es, gw cek lagi besok."
OK = "Gw kirim file-nya sore ini."
JUDGE = ("--judge", "command", "--judge-cmd", FAKE_CMD)


class CliBase(Base):
    def setUp(self):
        super().setUp()
        self.work = os.path.join(self.tmp, "work")
        os.mkdir(self.work)

    def put(self, name, text, raw=False):
        p = os.path.join(self.work, *name.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(text if raw else text.encode("utf-8"))
        return p

    def cli(self, *args, stdin=None, env=None):
        """Run in the work folder, without a shell, so globs reach the program unexpanded."""
        e = dict(os.environ, PYTHONPATH=SCRIPTS, IDGATE_DATA_DIR=os.path.join(self.tmp, "data"),
                 IDGATE_JUDGE_CMD_FORMAT="batch", PYTHONIOENCODING="utf-8", **(env or {}))
        return subprocess.run([sys.executable, "-m", "idgate"] + list(args), cwd=self.work, env=e,
                              input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=120)


class TestCheckMany(CliBase):
    def test_files_and_globs_in_one_report(self):
        self.put("a.md", BAD)
        self.put("docs/b.md", OK)
        self.put("docs/deep/c.md", "---\ntitle: x\n---\n" + BAD + " Lagi.")
        self.put("docs/node_modules/skip.md", BAD)
        r = self.cli("check", "a.md", "docs/**/*.md", "a.md", *JUDGE)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        lines = r.stdout.strip().split("\n")
        self.assertEqual(len(lines), 3, r.stdout)
        self.assertTrue(lines[0].startswith('FAIL  a.md: "ujung gunung es" -> baru sebagian kecil'), lines[0])
        self.assertTrue(lines[1].startswith("FAIL  docs/deep/c.md:"), lines[1])
        self.assertIn("3 texts: 1 ok, 2 to fix, 1 call", lines[2])

    def test_jsonl_on_stdin(self):
        rows = [{"id": "hero", "text": OK}, {"text": BAD, "kind": "message", "register": "casual"},
                {"id": "cta", "text": "Tiga langkah, udah.", "audience": "new users"}]
        stdin = "\n".join(json.dumps(x) for x in rows) + "\n\n"
        r = self.cli("check", "--jsonl", "--json", *JUDGE, stdin=stdin)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["texts"], d["ok"], d["fix"], d["down"]), (3, 1, 2, 0))
        self.assertEqual([x["id"] for x in d["results"]], ["hero", "line 2", "cta"])
        self.assertEqual(d["results"][1]["findings"][0]["quote"], "ujung gunung es")
        self.assertNotIn("findings", d["results"][0])

    def test_judge_down_holds(self):
        self.put("a.md", OK)
        r = self.cli("check", "a.md", *JUDGE, env={"FAKE_JUDGE_FAIL": "1"})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("HOLD  a.md: judge_unavailable", r.stdout)
        self.assertIn("1 judge unavailable", r.stdout)

    def test_long_report_is_capped(self):
        for i in range(23):
            self.put("%02d.md" % i, "Nomor %d.\nTiga langkah, udah." % i)
        r = self.cli("check", "*.md", "--lint-only")
        self.assertIn("and 3 more, --all to see them", r.stdout)
        self.assertEqual(r.stdout.count("FAIL "), 20)
        self.assertEqual(self.cli("check", "*.md", "--lint-only", "--all").stdout.count("FAIL "), 23)

    def test_input_errors_are_one_line(self):
        for args, stdin, word in ((("check", "no/such/*.md"), None, "no file matches"),
                                  (("check", "Gak ribet."), None, "Words to check go behind --text"),
                                  (("check", "--jsonl"), "{oops\n", "line 1 is not JSON"),
                                  (("check", "--jsonl"), '{"id": 1}\n', 'no "text"'),
                                  (("check",), None, "give one of"),
                                  (("check", "--file", "gone.md"), None, "gone.md")):
            r = self.cli(*args, *JUDGE, stdin=stdin)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn(word, r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_one_text_form_still_works(self):
        r = self.cli("check", "--text", OK, *JUDGE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASS"), r.stdout)


if __name__ == "__main__":
    unittest.main()
