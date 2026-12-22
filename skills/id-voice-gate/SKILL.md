---
name: id-voice-gate
description: Checks whether Indonesian text reads like a translation and gives a fix for each bad line. Run it on every Indonesian text you write or are asked about, before you show it or judge it yourself, even one sentence or a chat reply, because a model does not hear its own translated phrases. For posts, captions, web pages, app strings and subtitles, or when someone asks "is this natural?", "kaku gak?", "kayak terjemahan". Not for spelling, grammar, facts or other languages.
---

# id-voice-gate

Catches Indonesian that was thought in English and then translated, before it is published.

`SKILL_DIR` is the folder that holds this SKILL.md. Needs Python 3.9 or newer, no packages.

## Fast path

1. Write the text to a file.
2. Run `python SKILL_DIR/scripts/idgate.py check FILE`
3. It prints each bad quote with a fix. Apply them, keep the meaning.
4. Run the same check once more.

Many texts: put ALL of them in ONE command (`check a.md b.md "docs/**/*.md"`), never one command per text. Short texts that are not in files: `check --jsonl`, one `{"id","text"}` per line on stdin.

A label of one or two words ("Simpan", "Lihat harga") is not worth a judge call: use `lint --text "..."` (offline, free).

## Exit codes

0 pass, 1 fix it, 2 not judged. Never publish on 2: tell the user the judge was not available.

## Other jobs

All start with `python SKILL_DIR/scripts/idgate.py`.

| Job | Command |
| --- | --- |
| Put the judge's fixes into text or markdown files | `fix FILE --dry-run`, then `fix FILE` |
| Print text that is safe to publish (may rewrite) | `gate FILE --kind caption` |
| Locale files, pages, app strings, subtitles | `site PATH --lint-only`, then without `--lint-only`; `--fix` writes back |
| Also read TS, TSX and JSX | `site PATH --include-ts` |
| Which judge, is it logged in | `doctor` (`--call` sends a tiny test request) |
| Pre-commit hook, lint only | `init --site` |
| Your own style guide | `guide new NAME`, then `check FILE --guide NAME.md` |
| Measure a judge on the test set | `bench` |

`--kind`: post, caption, page, heading, message. `--register casual|formal` when the automatic choice is wrong. `--judge` picks the judge; the default `auto` takes the first one it finds and names it. `--help` after any command lists its flags.

## Rules that must never be broken

1. Check the final text, at the point where it leaves: queue, site, message.
2. Exit 1 or 2: hold the text. Never publish the original "because the judge was down".
3. After `gate`, publish the text it printed, not the original.
4. Text a person already approved gets `check` or `gate --no-rewrite` only. Never publish a rewrite they have not seen.
5. A fix changes wording only: keep numbers, names, links, hashtags, mentions, placeholders and negations.
6. Do not change quotes or testimonials from other people.
7. Do not edit a guide or a rule to make a text pass. Fix the text.
8. English office words left in English ("skip dulu", "deadline") are fine. Do not translate them by hand.
