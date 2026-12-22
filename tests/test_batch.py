# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""Batch judge, cache, register, lint-before-judge and repair. Offline: the judge is fake_judge.py."""
import json
import os
import re
import sys
import unittest

from test_idgate import FAKE_CMD, Base, idgate, core, judges

from idgate import batch, cache

NEW_RULES = ("problemnya_apa stay_tuned secara_default pergantian_masa teladan jangkau_kami tools_lain "
             "tahan_ke_cahaya halaman_yang_sama pengubah_permainan level_berikutnya penghujung_hari potong_ke").split()


def judge_set():
    with open(os.path.join(core.PKG_DIR, "judge_set.jsonl"), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


class BatchBase(Base):
    def setUp(self):
        super().setUp()
        self._env = dict(os.environ)
        self.log = os.path.join(self.tmp, "asked.jsonl")
        os.environ.update(IDGATE_JUDGE_CMD_FORMAT="batch", FAKE_JUDGE_LOG=self.log)
        core.SETTINGS.backend, core.SETTINGS.judge_cmd = "command", FAKE_CMD

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        super().tearDown()

    def asked(self):
        """One list of texts per judge call."""
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            return [[r["text"] for r in json.loads(line)] for line in fh]

    def many(self, texts, **kw):
        return idgate.check_many([{"text": t} for t in texts], **kw)


PLAIN = ["Gw kirim file nomor %d sore ini." % i for i in range(30)]
BAD_ONE = "Ini baru ujung gunung es, gw cek lagi besok."


class TestBatch(BatchBase):
    def test_twelve_texts_per_call(self):
        out = self.many(PLAIN)
        self.assertEqual(sorted(len(c) for c in self.asked()), [6, 12, 12])
        self.assertTrue(all(r["pass"] for r in out))
        self.assertTrue(out[0]["judge"]["ok"])

    def test_character_limit_splits_calls(self):
        self.many(["Gw cek nomor %d. " % i + "kata " * 450 for i in range(4)])
        self.assertEqual(len(self.asked()), 2)

    def test_shuffled_answer_is_mapped_by_number(self):
        os.environ["FAKE_JUDGE_SHUFFLE"] = "1"
        out = self.many([PLAIN[0], BAD_ONE, PLAIN[1]])
        self.assertEqual([r["pass"] for r in out], [True, False, True])
        self.assertEqual(out[1]["judge"]["calques"][0]["quote"], "ujung gunung es")

    def test_missing_answer_is_asked_again_alone(self):
        os.environ["FAKE_JUDGE_DROP_ONCE"] = os.path.join(self.tmp, "once")
        out = self.many(PLAIN[:3])
        self.assertTrue(all(r["pass"] for r in out))
        self.assertEqual(self.asked()[1], [PLAIN[2]])

    def test_missing_twice_fails_closed_and_the_rest_stand(self):
        os.environ["FAKE_JUDGE_DROP"] = "nomor 1 "
        out = self.many(PLAIN[:3])
        self.assertEqual([r["pass"] for r in out], [True, False, True])
        self.assertFalse(out[1]["judge_available"])
        self.assertEqual(len(self.asked()), 2)

    def test_outage_fails_closed(self):
        os.environ["FAKE_JUDGE_FAIL"] = "1"
        out = self.many(PLAIN[:2])
        self.assertEqual([(r["pass"], r["judge_available"]) for r in out], [(False, False)] * 2)

    def test_cache_per_paragraph(self):
        paras = ["Gw cek bagian %s. " % n + "datanya aman " * 80 for n in ("satu", "dua", "tiga")]
        self.assertEqual(len(batch.chunks("\n\n".join(paras))), 3)
        self.many(["\n\n".join(paras)])
        paras[1] += "tambahan"
        os.remove(self.log)
        self.many(["\n\n".join(paras)])
        self.assertEqual(self.asked(), [[paras[1].strip()]])
        self.assertEqual(cache.stats(self.tmp)["entries"], 4)
        self.assertEqual(cache.clear(self.tmp), 4)

    def test_lint_block_and_nothing_to_judge_skip_the_judge(self):
        out = self.many(["Tiga langkah, udah.", "Rp 50.000", "Get started for free", "OK"])
        self.assertEqual(self.asked(), [])
        self.assertEqual([r["judge"]["why"] for r in out], ["lint block"] + ["nothing to judge"] * 3)
        self.assertEqual([r["pass"] for r in out], [False, True, True, True])
        self.many(["Tiga langkah, udah."], full=True)
        self.assertEqual(len(self.asked()), 1)

    def test_nit_never_fails(self):
        r = self.many(["Gw seneng banget banget hari ini."])[0]
        self.assertTrue(r["pass"], r["reason"])
        self.assertEqual((r["judge"]["score"], r["judge"]["nits"][0]["fix"]), (4, "banget"))


class TestBatchGate(BatchBase):
    def test_patch_from_fixes_without_a_rewrite_call(self):
        g = idgate.gate(BAD_ONE, "post")
        self.assertTrue(g["passed"], g["report"]["reason"])
        self.assertEqual(g["final_text"], BAD_ONE.replace("ujung gunung es", "baru sebagian kecil"))
        self.assertEqual(g["report"]["history"][0]["fix_mode"], "patch_calque")
        self.assertEqual(len(self.asked()), 2)

    def test_lint_block_goes_to_the_full_rewrite(self):
        g = idgate.gate("Lo buka aja. Tiga langkah, udah.", "post")
        self.assertTrue(g["passed"], g["report"]["reason"])
        self.assertIn("Cuma tiga langkah.", g["final_text"])


class TestCli(BatchBase):
    def test_sweep_uses_one_call_and_prints_the_summary(self):
        folder = os.path.join(self.tmp, "docs")
        os.mkdir(folder)
        for i in range(3):
            with open(os.path.join(folder, "%d.md" % i), "w", encoding="utf-8") as fh:
                fh.write(PLAIN[i])
        r = self.run_cli("sweep", "--dir", folder, "--judge", "command", "--judge-cmd", FAKE_CMD,
                         env={"IDGATE_JUDGE_CMD_FORMAT": "batch"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 texts: 3 ok, 0 to fix, 1 call", r.stdout)

    def test_cache_stats_and_clear(self):
        self.many(PLAIN[:2])
        self.assertIn("2 verdicts", self.run_cli("cache", "stats").stdout)
        self.assertIn("2 verdicts removed", self.run_cli("cache", "clear").stdout)


class TestEngine(Base):
    def test_flag_fallback_and_env_cleaning(self):
        self.assertEqual(judges.clean_env({"CLAUDECODE": "1", "CLAUDE_CODE_X": "1", "CLAUDE_CODE_USE_VERTEX": "1",
                                           "PATH": "p"}), {"CLAUDE_CODE_USE_VERTEX": "1", "PATH": "p"})
        fake = os.path.join(self.tmp, "old.py")
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write("import sys, json\n"
                     "if '--no-chrome' in sys.argv:\n    sys.exit(\"error: unknown option '--no-chrome'\")\n"
                     "print(json.dumps({'type': 'result', 'result': 'fine', 'usage': {'input_tokens': 7}}))\n")
        wrapper = os.path.join(self.tmp, "claude.cmd" if os.name == "nt" else "claude")
        with open(wrapper, "w") as fh:
            fh.write(('@"%s" "%s" %%*\n' if os.name == "nt" else '#!/bin/sh\nexec "%s" "%s" "$@"\n')
                     % (sys.executable, fake))
        os.chmod(wrapper, 0o755)
        os.environ["CLAUDE_BIN"] = wrapper
        before = judges.stats()
        try:
            self.assertEqual(judges.send("claude-cli", "s", "u", "m"), "fine")
            self.assertIn("--no-chrome", judges._DROPPED)
        finally:
            os.environ.pop("CLAUDE_BIN")
            judges._DROPPED.clear()
        self.assertEqual(judges.stats_since(before)["tokens_in"], 7)

    def test_register_on_the_judge_set(self):
        rows = judge_set()
        wrong = [r for r in rows if core.detect_register(r["text"]) != r["register"]]
        # Known limit, 44 of 48: these four casual texts hold no marker at all, and a tie is formal.
        self.assertEqual([r["id"] for r in wrong], ["g15", "b10", "b15", "b16"])
        self.assertEqual([r["register"] for r in wrong], ["casual"] * 4)

    def test_new_rules_have_no_false_hits(self):
        texts = [r["text"] for r in judge_set() if not r["bad"]]
        self.assertEqual(len(texts), 24)
        for name in ("jakarta-casual", "formal"):
            with open(os.path.join(core.GUIDES_DIR, name + ".md"), encoding="utf-8") as fh:
                texts += re.findall(r"\*\*Sesudah:\*\* (.+)", fh.read())
        texts += [r["example_good"] for r in core.load_rules()["rules"]]
        for t in texts:
            hits = [f["rule"] for f in idgate.lint(t, "post", {"register": "casual"}) if f["rule"] in NEW_RULES]
            self.assertEqual(hits, [], t)


if __name__ == "__main__":
    unittest.main()
