# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""The new guides ship and are small, their good examples pass lint, `guide new` works."""
import os
import unittest

from test_many import CliBase

from idgate import core


class TestGuides(CliBase):
    def test_new_guides(self):
        for name in ("ui-microcopy", "customer-service"):
            with self.subTest(name):
                text = core.guide_text("formal", name)
                self.assertLess(len(text), 5500)
                self.assertNotRegex(text, "[\u2013\u2014]")
                rows = [r.split("|")[2:-1] for r in text.split("\n") if r.startswith("| ")][1:]
                good = [c.strip() for r in rows for c in r]
                self.assertGreaterEqual(len(good), 5)
                self.assertEqual([(g, f["rule"]) for g in good for f in core.blocking(core.lint(g, "message"))], [])

    def test_guide_new(self):
        p = self.cli("guide", "new", "my-brand")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.work, "my-brand.md")))
        self.assertEqual(self.cli("guide", "new", "my-brand").returncode, 2)
        self.assertEqual(self.cli("guide", "new", "../x").returncode, 2)


if __name__ == "__main__":
    unittest.main()
