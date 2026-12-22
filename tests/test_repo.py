# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""The repo itself: versions, directory rules, SKILL.md, evals, dashes and private strings."""
import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(ROOT, "skills", "id-voice-gate")
IMAGES = (".png", ".gif", ".jpg", ".jpeg", ".webp")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def tracked():
    """Tracked files, plus new ones git does not ignore."""
    out = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT)
    return [p for p in out.decode("utf-8").split("\0") if p and os.path.exists(os.path.join(ROOT, p))]


class TestRepo(unittest.TestCase):
    def test_one_version_everywhere(self):
        version = read("VERSION").strip()
        market = json.loads(read(".claude-plugin", "marketplace.json"))
        out = subprocess.check_output(
            [sys.executable, os.path.join(SKILL_DIR, "scripts", "idgate.py"), "--version"])
        self.assertEqual(json.loads(read(".claude-plugin", "plugin.json"))["version"], version)
        self.assertEqual(market["metadata"]["version"], version)
        self.assertEqual(market["plugins"][0]["version"], version)
        self.assertIn(version, out.decode())
        self.assertIn('version = "%s"' % version, read("pyproject.toml"))
        self.assertEqual(re.search(r"^## \[([\d.]+)\]", read("CHANGELOG.md"), re.M).group(1), version)
        self.assertIn("@v%s" % version, read("examples", "github", "id-voice-gate.yml"))
        self.assertIn("rev: v%s" % version, read(".pre-commit-hooks.yaml"))

    def test_directory_rules(self):
        for path in tracked():
            full = os.path.join(ROOT, path)
            self.assertFalse(os.path.islink(full), path)
            if not path.lower().endswith(IMAGES):
                self.assertLess(os.path.getsize(full), 256 * 1024, path)
                with open(full, "rb") as f:
                    self.assertNotIn(b"\0", f.read(), path)
        self.assertFalse(os.path.exists(os.path.join(ROOT, ".gitmodules")))
        self.assertNotIn("export-ignore", read(".gitattributes"))
        for name in ("plugin.json", "marketplace.json"):
            self.assertNotIn('"..', read(".claude-plugin", name))

    def test_skill_file(self):
        text = read("skills", "id-voice-gate", "SKILL.md")
        front = re.match(r"---\n(.*?)\n---\n", text, re.S).group(1)
        meta = dict(line.split(": ", 1) for line in front.splitlines() if ": " in line)
        self.assertEqual(meta["name"], "id-voice-gate")
        self.assertLessEqual(len(meta["description"]), 500)
        self.assertRegex(meta["description"], "Use when|Run it on")   # it says when to use it, not only what it is
        self.assertLess(len(text.encode("utf-8")), 12 * 1024)

    def test_paths_named_in_skill_exist(self):
        text = read("skills", "id-voice-gate", "SKILL.md")
        named = re.findall(r"(?:scripts|references|assets)/[\w./-]*\w", text)
        self.assertTrue(named)
        for path in named:
            self.assertTrue(os.path.exists(os.path.join(SKILL_DIR, path)), path)

    def test_doc_links_exist(self):
        for path in tracked():
            if not path.endswith(".md"):
                continue
            for link in re.findall(r"\]\(([^)#\s]+)", read(path)):
                if "://" not in link:
                    target = os.path.join(ROOT, os.path.dirname(path), link)
                    self.assertTrue(os.path.exists(target), "%s -> %s" % (path, link))

    def test_no_long_dashes(self):
        for path in tracked():
            if path.endswith((".md", ".py")):
                self.assertIsNone(re.search("[\u2013\u2014]", read(path)), path)

    def test_no_private_strings(self):
        # Built from pieces so this file does not match itself.
        bad = re.compile("|".join([
            "/ho" + "me/", r"C:\\+Us" + "ers", "@gm" + "ail",
            r"\bsk-[A-Za-z0-9_-]{20,}", r"\bgh[pousr]_[A-Za-z0-9]{30,}",
            r"\bAKIA[0-9A-Z]{16}", r"\bAIza[0-9A-Za-z_-]{35}", r"\bxox[abp]-[0-9A-Za-z-]{20,}"]))
        for path in tracked():
            if path.lower().endswith(IMAGES):
                continue
            found = bad.search(read(path))
            self.assertIsNone(found, "%s: %s" % (path, found and found.group(0)))

    def test_evals(self):
        data = json.loads(read("evals", "evals.json"))
        self.assertEqual(data["skill_name"], "id-voice-gate")
        self.assertTrue(6 <= len(data["evals"]) <= 10)
        self.assertEqual(len({e["id"] for e in data["evals"]}), len(data["evals"]))
        for e in data["evals"]:
            self.assertTrue(e["prompt"] and e["expected"])
            self.assertIsInstance(e["files"], list)


if __name__ == "__main__":
    unittest.main()
