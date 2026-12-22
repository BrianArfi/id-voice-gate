# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`fix` changes the flagged words and not one other byte. Offline: the judge is fake_judge.py."""
import os
import unittest

from test_idgate import FAKE_CMD
from test_many import CliBase

from idgate import fix

JUDGE = ("--judge", "command", "--judge-cmd", FAKE_CMD)
Q, F = "ujung gunung es", "baru sebagian kecil"
KEPT = [
    "---", "title: ujung gunung es", "---",
    "```", "ujung gunung es", "```",
    "> ujung gunung es",
    "Kode `ujung gunung es`, kutipan \"ujung gunung es\" dan \u201cujung gunung es\u201d.",
    "[link](https://example.com/a b) {nama} {{ujung}} <b title='ujung gunung es'>x</b>",
    "",
    "    ujung gunung es",
    "",
]
DOC = "\r\n".join(KEPT + ["Ini baru ujung gunung es, {nama}.", "Lagi ujung gunung es.", ""])


class TestFix(CliBase):
    def read(self, p):
        with open(p, "rb") as fh:
            return fh.read()

    def test_only_prose_changes_and_bytes_stay(self):
        data = fix.BOM + DOC.encode("utf-8")
        p = self.put("a.md", data, raw=True)
        r = self.cli("fix", "a.md", "--dry-run", *JUDGE)
        self.assertEqual(self.read(p), data)
        self.assertIn("would change 1 of 1 file", r.stdout, r.stdout + r.stderr)
        self.assertEqual(r.returncode, 1)
        r = self.cli("fix", "a.md", *JUDGE)
        want = data.replace(b"Ini baru ujung gunung es", ("Ini baru " + F).encode()) \
                   .replace(b"Lagi ujung gunung es", ("Lagi " + F).encode())
        self.assertEqual(self.read(p), want, r.stdout + r.stderr)
        self.assertIn("a.md:", r.stdout)
        self.assertEqual(r.returncode, 1, r.stdout)  # the judge still reads the protected quote
        self.assertEqual(os.listdir(self.work), ["a.md"])

    def test_many_files_and_clean_file_untouched(self):
        a = self.put("a.md", "Ini " + Q + ".\n")
        b = self.put("b.md", "Gw kirim file-nya sore ini.")
        stamp = os.stat(b).st_mtime_ns
        r = self.cli("fix", "*.md", *JUDGE)
        self.assertEqual(self.read(a), ("Ini " + F + ".\n").encode())
        self.assertEqual(os.stat(b).st_mtime_ns, stamp)
        self.assertIn("changed 1 of 2 files", r.stdout)

    def test_judge_down_and_wrong_input_write_nothing(self):
        p = self.put("a.md", "Ini " + Q + ".")
        r = self.cli("fix", "a.md", *JUDGE, env={"FAKE_JUDGE_FAIL": "1"})
        self.assertEqual(r.returncode, 2, r.stdout)
        self.put("x.json", "{}")
        self.assertIn("site --fix", self.cli("fix", "x.json", *JUDGE).stderr)
        self.assertIn("needs a judge", self.cli("fix", "a.md", "--judge", "none").stderr)
        self.assertEqual(self.read(p), ("Ini " + Q + ".").encode())

    def test_plan_refuses_unsafe_fixes(self):
        for text, quote, new in (("Ada 3 hal", "3 hal", "tiga hal"),            # number lost
                                 ("Halo {nama} ya", "Halo {nama}", "Hai kamu"),  # placeholder lost
                                 ("kata `x` ini", "`x` ini", "itu"),             # code lost
                                 ('bilang "a b" ya', "a b", "c"),                # inside a quote
                                 ("kerjaan", "kerja", "tugas")):                 # inside a word
            edits, left = fix.plan(text, [{"quote": quote, "fix": new}])
            self.assertEqual((edits, len(left)), ([], 1), text)
        edits, _ = fix.plan("Halo {nama} ya", [{"quote": "Halo {nama}", "fix": "Hai {nama}"}])
        self.assertEqual(fix.apply("Halo {nama} ya", edits), "Hai {nama} ya")


if __name__ == "__main__":
    unittest.main()
