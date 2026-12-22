# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""codex-cli, gemini-cli and openai-compatible against fake programs and a local server."""
import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from test_idgate import HERE, Base, idgate, core, judges

import fake_judge

BAD = "Ini baru ujung gunung es, gw cek lagi besok."
OK = "Gw kirim file-nya sore ini."

# A fake codex or gemini. It writes what it got to FAKE_SEEN and answers like a batch judge,
# to the --output-last-message file (codex) or in a code fence on stdout (gemini).
FAKE_CLI = r'''
import json, os, sys, time
sys.path.insert(0, %r)
import fake_judge
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
args, prompt = sys.argv[1:], sys.stdin.read()
with open(os.environ["FAKE_SEEN"], "w", encoding="utf-8") as fh:
    json.dump({"argv": args, "prompt": prompt, "cwd": os.getcwd()}, fh)
if os.environ.get("FAKE_SLEEP"):
    time.sleep(float(os.environ["FAKE_SLEEP"]))
if os.environ.get("FAKE_EXIT"):
    sys.stderr.write("not logged in\n")
    sys.exit(int(os.environ["FAKE_EXIT"]))
rows = json.loads(prompt.rstrip().split("\n")[-1])
answer = json.dumps({"r": [fake_judge.batch_entry(r) for r in rows]}, ensure_ascii=False)
if "--output-last-message" in args:
    if not os.environ.get("FAKE_NO_FILE"):
        with open(args[args.index("--output-last-message") + 1], "w", encoding="utf-8") as fh:
            fh.write(answer)
    print("session log, not the answer")
else:
    print("```json\n" + answer + "\n```")
''' % HERE


class SavedSettings(Base):
    def setUp(self):
        super().setUp()
        self._saved = dict(os.environ)
        self._model = core.SETTINGS.model
        core.SETTINGS.model = ""

    def tearDown(self):
        core.SETTINGS.model = self._model
        core.SETTINGS.timeout = 240
        os.environ.clear()
        os.environ.update(self._saved)
        super().tearDown()

    def many(self, *texts, **kw):
        return idgate.check_many([{"text": t} for t in texts], **kw)


class CliCases:
    """Shared by both command line backends."""

    def setUp(self):
        super().setUp()
        fake = os.path.join(self.tmp, "fake_cli.py")
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write(FAKE_CLI)
        # A wrapper like the npm shim: the real program is a child of cmd.exe or sh.
        wrapper = os.path.join(self.tmp, "tool.cmd" if os.name == "nt" else "tool")
        with open(wrapper, "w") as fh:
            fh.write(('@"%s" "%s" %%*\n' if os.name == "nt" else '#!/bin/sh\n"%s" "%s" "$@"\n')
                     % (sys.executable, fake))
        os.chmod(wrapper, 0o755)
        self.seen_path = os.path.join(self.tmp, "seen.json")
        os.environ.update({self.VAR: wrapper, "FAKE_SEEN": self.seen_path})
        core.SETTINGS.backend = self.BACKEND

    def seen(self):
        with open(self.seen_path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_batch_verdicts(self):
        out = self.many(OK, BAD)
        self.assertEqual([r["pass"] for r in out], [True, False], [r["reason"] for r in out])
        self.assertEqual(out[1]["judge"]["backend"], self.BACKEND)
        seen = self.seen()
        self.assertIn("ujung gunung es", seen["prompt"])
        self.assertIn("idgate-cwd-", seen["cwd"])
        self.assertNotIn("--model", seen["argv"])

    def test_model_is_passed_on(self):
        core.SETTINGS.model = "small-1"
        self.many(OK)
        argv = self.seen()["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "small-1")

    def test_exit_code_fails_closed(self):
        os.environ["FAKE_EXIT"] = "1"
        r = self.many(OK)[0]
        self.assertEqual((r["pass"], r["judge_available"]), (False, False))
        self.assertIn("not logged in", r["reason"])

    def test_timeout_kills_the_whole_process_tree(self):
        os.environ["FAKE_SLEEP"] = "20"
        core.SETTINGS.timeout = 2
        t0 = time.time()
        r = self.many(OK)[0]
        self.assertLess(time.time() - t0, 12)
        self.assertEqual((r["pass"], r["judge_available"]), (False, False))
        self.assertIn("timed out", r["reason"])


class TestCodexCli(CliCases, SavedSettings):
    VAR, BACKEND = "CODEX_BIN", "codex-cli"

    def test_read_only_and_no_answer_file(self):
        self.many(OK)
        argv = self.seen()["argv"]
        self.assertEqual(argv[:3], ["exec", "--sandbox", "read-only"])
        self.assertEqual(argv[-1], "-")
        os.environ["FAKE_NO_FILE"] = "1"
        r = self.many(BAD)[0]
        self.assertFalse(r["judge_available"])
        self.assertIn("no answer file", r["reason"])


class TestGeminiCli(CliCases, SavedSettings):
    VAR, BACKEND = "GEMINI_BIN", "gemini-cli"


class Handler(BaseHTTPRequestHandler):
    seen = []
    reply = None  # (status, body bytes), or None to judge the prompt

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        Handler.seen.append({"path": self.path, "auth": self.headers.get("authorization"), "body": body})
        if Handler.reply:
            status, out = Handler.reply
        else:
            rows = json.loads(body["messages"][-1]["content"].rstrip().split("\n")[-1])
            answer = json.dumps({"r": [fake_judge.batch_entry(r) for r in rows]})
            status, out = 200, json.dumps({"choices": [{"message": {"content": answer}}],
                                           "usage": {"prompt_tokens": 100, "completion_tokens": 20}}).encode()
        self.send_response(status)
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class TestOpenAiCompatible(SavedSettings):
    def setUp(self):
        super().setUp()
        Handler.seen, Handler.reply = [], None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        os.environ.update(IDGATE_BASE_URL="http://127.0.0.1:%d/v1/" % self.server.server_port,
                          IDGATE_API_KEY="made-up-key", NO_PROXY="127.0.0.1")
        core.SETTINGS.backend, core.SETTINGS.model = "openai-compatible", "local-1"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def test_batch_verdicts_and_usage(self):
        before = judges.stats()
        out = self.many(OK, BAD)
        self.assertEqual([r["pass"] for r in out], [True, False], [r["reason"] for r in out])
        req = Handler.seen[0]
        self.assertEqual((req["path"], req["auth"], req["body"]["model"]),
                         ("/v1/chat/completions", "Bearer made-up-key", "local-1"))
        self.assertEqual([m["role"] for m in req["body"]["messages"]], ["system", "user"])
        u = judges.stats_since(before)
        self.assertEqual((u["calls"], u["tokens_in"], u["tokens_out"]), (1, 100, 20))

    def test_bad_answers_fail_closed(self):
        for status, body, word in ((401, b'{"error":"bad key"}', "HTTP 401"),
                                   (200, b"<html>proxy</html>", "unreachable"),
                                   (200, b'{"choices":[]}', "choices[0]"),
                                   (200, b"[1]", "choices[0]")):
            Handler.reply = (status, body)
            r = self.many(OK, use_cache=False)[0]
            self.assertEqual((r["pass"], r["judge_available"]), (False, False), body)
            self.assertIn(word, r["reason"])

    def test_no_model_names_the_fix(self):
        core.SETTINGS.model = ""
        r = self.many(OK)[0]
        self.assertIn("IDGATE_MODEL", r["reason"])


if __name__ == "__main__":
    unittest.main()
