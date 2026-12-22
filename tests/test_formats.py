# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""App and subtitle formats: change one string, every other byte stays the same."""
import os
import unittest

from test_many import JUDGE, CliBase

from idgate import formats, site

BOM = "\ufeff"
OLD = "Pelajari lebih lanjut"
NEW = "Lihat cara kerjanya"

# name -> (file name, source with @ where the string under test is written, how it is written
#          before, how it must be written after)
SIMPLE = {
    "android": ("res/values-in/strings.xml", BOM + '<?xml version="1.0" encoding="utf-8"?>\r\n<resources>\r\n'
                '    <!-- <string name="old">Lama</string> -->\r\n    <string name="a">@</string>\r\n'
                '    <string name="skip" translatable="false">Jangan diubah</string>\r\n</resources>\r\n', OLD, NEW),
    "arb": ("lib/app_id.arb", BOM + '{\r\n  "@@locale": "id",\r\n  "more": "@",\r\n'
            '  "@more": {"description": "Tombol di halaman depan"}\r\n}', OLD, NEW),
    "po": ("po/id.po", '# komentar\nmsgid ""\nmsgstr "Language: id\\n"\n\n#: a.c:1\nmsgid "Learn more"\nmsgstr "@"\n',
           OLD, NEW),
    "strings": ("id.lproj/Localizable.strings", '/* "a" = "bukan"; */\r\n"more" = "@"; // catatan\r\n', OLD, NEW),
    "xcstrings": ("App.xcstrings", '{"sourceLanguage":"en","strings":{"Learn more":{"localizations":{\n'
                  '  "en":{"stringUnit":{"state":"translated","value":"Learn more"}},\n'
                  '  "id":{"stringUnit":{"state":"translated","value":"@"}}}}}}\n', OLD, NEW),
    "properties": ("messages_id.properties", "# komentar = bukan\r\nhome.more = @\r\n", OLD, NEW),
    "yaml": ("config/locales/id.yml", BOM + 'id:\r\n  # komentar\r\n  home:\r\n    more: "@"  # tombol\r\n'
             '    other: 3\r\n', OLD, NEW),
    "yaml-plain": ("locales/id/a.yaml", "home:\n  - more: @ # tombol\n", OLD, NEW),
    "yaml-single": ("id.yaml", "more: '@'\n", OLD, NEW),
    "csv": ("copy.csv", BOM + 'key,en,id\r\nmore,"Learn, more",@\r\nx,Y,"Simpan ""dulu"""\r\n', OLD, NEW),
    "srt": ("movie.id.srt", "1\r\n00:00:01,000 --> 00:00:03,000\r\n@\r\n\r\n2\r\n00:00:04,000 --> 00:00:05,000\r\n"
            "Sampai besok.\r\n", OLD, NEW),
    "vtt": ("a.vtt", "WEBVTT\n\nNOTE bukan teks\n\nintro\n00:01.000 --> 00:03.000 align:start\n@\n", OLD, NEW),
    "jsx": ("src/Home.tsx", "// <p>bukan ini</p>\nexport const A = () => (\n  <a href='/x'\n     onClick={() => go()}>\n"
            "    @\n  </a>\n);\n", OLD, NEW),
}


class TestRoundTrip(CliBase):
    def units(self, name, source):
        path = self.put(name, source.encode("utf-8"), raw=True)
        return path, site.extract([path], include_ts=True)

    def rewrite(self, name, source, old_text, new_text):
        path, units = self.units(name, source)
        hit = [u for u in units if u["judgeText"] == old_text]
        self.assertEqual(len(hit), 1, "%s: %r" % (name, [u["judgeText"] for u in units]))
        u = hit[0]
        applied, skipped = site.apply_rewrites(
            [{"id": u["id"], "file": path, "from": old_text, "to": new_text}], include_ts=True)
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8"), applied, skipped

    def check(self, name, source, before, after, old_text, new_text):
        got, applied, skipped = self.rewrite(name, source.replace("@", before, 1) if "@" in source else source,
                                             old_text, new_text)
        want = source.replace("@", after, 1)
        self.assertEqual((got, len(applied), skipped), (want, 1, []))

    def test_every_format_changes_only_the_string(self):
        for label, (name, source, before, after) in SIMPLE.items():
            with self.subTest(label):
                # "@@locale" and "@more" in .arb are not the marker
                mark = source.replace("@@locale", "\x00").replace('"@more"', "\x01")
                src = mark.replace("@", "\x02").replace("\x00", "@@locale").replace("\x01", '"@more"')
                got, applied, skipped = self.rewrite(name, src.replace("\x02", before), before, after)
                self.assertEqual((got, len(applied), skipped), (src.replace("\x02", after), 1, []))

    def test_placeholders_are_never_lost(self):
        path, units = self.units("res/values-in/strings.xml",
                                 '<resources><string name="a">Halo %1$s, ada %d pesan baru.</string></resources>')
        u = units[0]
        self.assertIsNone(site.render_unit(u, "Halo, ada pesan baru."))
        self.assertIsNotNone(site.render_unit(u, "Ada %d pesan baru, %1$s."))
        icu = "{n, plural, one {# pesan baru} other {# pesan baru}}"
        self.assertEqual(formats.placeholders(icu), formats.placeholders(icu.replace("pesan", "kabar")))
        self.assertNotEqual(formats.placeholders(icu), formats.placeholders(icu.replace("other", "lainnya")))

    def test_android_escapes_tags_cdata_and_plurals(self):
        src = ('<resources>\n  <string name="a">Jum\\\'at ini <b>gratis</b> buat %s &amp; tim</string>\n'
               '  <string name="c"><![CDATA[Klik <u>di sini</u> buat daftar]]></string>\n'
               '  <plurals name="n">\n    <item quantity="other">%d pesan baru buat kamu</item>\n  </plurals>\n'
               '  <string-array name="s"><item>"Simpan dulu, ya"</item></string-array>\n</resources>\n')
        _, units = self.units("values/strings.xml", src)
        self.assertEqual([(u["key"], u["judgeText"]) for u in units], [
            ("a", "Jum'at ini <b>gratis</b> buat %s & tim"), ("c", "Klik <u>di sini</u> buat daftar"),
            ("n.other", "%d pesan baru buat kamu"), ("s.0", "Simpan dulu, ya")])
        self.check("values/strings.xml", src.replace("Jum\\'at ini", "@"), "Jum\\'at ini", "Hari Jum\\'at",
                   "Jum'at ini <b>gratis</b> buat %s & tim", "Hari Jum'at <b>gratis</b> buat %s & tim")
        self.check("values/strings.xml", src.replace("pesan baru", "@"), "pesan baru", "kabar baru",
                   "%d pesan baru buat kamu", "%d kabar baru buat kamu")
        self.check("values/strings.xml", src.replace("di sini", "@"), "di sini", "sini",
                   "Klik <u>di sini</u> buat daftar", "Klik <u>sini</u> buat daftar")

    def test_po_plural_and_long_lines(self):
        src = ('msgid ""\nmsgstr ""\n"Language: id\\n"\n\nmsgid "file"\nmsgid_plural "files"\n'
               'msgstr[0] "%d berkas dipilih"\n\nmsgid "x"\nmsgstr ""\n"Baris pertama buat kamu.\\n"\n'
               '"Baris \\"kedua\\" juga."\n\n#~ msgstr "lama sekali"\n')
        _, units = self.units("id.po", src)
        self.assertEqual([u["judgeText"] for u in units],
                         ["%d berkas dipilih", 'Baris pertama buat kamu.\nBaris "kedua" juga.'])
        self.check("id.po", src.replace("dipilih", "@"), "dipilih", "kepilih",
                   "%d berkas dipilih", "%d berkas kepilih")
        self.check("id.po", src.replace("juga", "@"), "juga", "pun",
                   units[1]["judgeText"], units[1]["judgeText"].replace("juga", "pun"))

    def test_yaml_block_strings_and_what_is_left_alone(self):
        src = ("id:\n  body: |\n    Baris pertama buat kamu.\n    Baris kedua juga.\n\n  fold: >-\n"
               "    Kalimat ini disambung\n    jadi satu baris.\n  split: kalimat ini\n    dipecah dua baris\n"
               "  ref: *umum\n  list: [simpan, hapus]\nen:\n  body: simpan dulu\n")
        _, units = self.units("app.yml", src)
        self.assertEqual([u["judgeText"] for u in units],
                         ["Baris pertama buat kamu.\nBaris kedua juga.", "Kalimat ini disambung jadi satu baris."])
        self.check("app.yml", src.replace("Baris kedua juga.", "@"), "Baris kedua juga.", "Baris kedua pun.",
                   units[0]["judgeText"], "Baris pertama buat kamu.\nBaris kedua pun.")
        got, applied, _ = self.rewrite("app.yml", src, units[1]["judgeText"], "Ini satu baris aja.")
        self.assertEqual((got, len(applied)), (src.replace(
            "Kalimat ini disambung\n    jadi satu baris.", "Ini satu baris aja."), 1))

    def test_properties_escapes_and_continuation(self):
        src = "a=Simpan dulu \\\n    baru keluar\\u002e\nb=Hapus\\tsemua data kamu\n"
        _, units = self.units("id.properties", src)
        self.assertEqual([u["judgeText"] for u in units], ["Simpan dulu baru keluar.", "Hapus\tsemua data kamu"])
        self.check("id.properties", src.replace("Hapus", "@"), "Hapus", "Buang",
                   "Hapus\tsemua data kamu", "Buang\tsemua data kamu")

    def test_subtitle_lines_stay_short(self):
        src = "1\n00:00:01,000 --> 00:00:04,000\nKita mulai dari yang paling gampang\ndulu ya, biar gak bingung.\n"
        old = "Kita mulai dari yang paling gampang dulu ya, biar gak bingung."
        new = "Kita mulai dari bagian yang paling gampang dulu ya, biar semuanya gak bingung di tengah jalan nanti."
        got, applied, _ = self.rewrite("a.id.srt", src, old, new)
        rows = got.split("\n")[2:-1]
        self.assertEqual((" ".join(rows), len(applied)), (new, 1))
        self.assertLessEqual(max(map(len, rows)), 42)

    def test_utf16_strings_file_keeps_its_encoding(self):
        src = '\ufeff"a" = "Pelajari lebih lanjut";\n'
        path = self.put("id.lproj/L.strings", src.encode("utf-16-le"), raw=True)
        u = site.extract([path])[0]
        site.apply_rewrites([{"id": u["id"], "file": path, "from": u["judgeText"], "to": NEW}])
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), src.replace(OLD, NEW).encode("utf-16-le"))

    def test_site_fix_from_the_command_line(self):
        src = '<resources>\r\n  <string name="a">%s</string>\r\n</resources>\r\n'
        path = self.put("res/values-in/strings.xml", (src % OLD).encode("utf-8"), raw=True)
        p = self.cli("site", "res", "--fix", *JUDGE)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), (src % NEW).encode("utf-8"))
        self.assertIn("1 strings rewritten", p.stdout)
        self.assertEqual(os.path.basename(path), "strings.xml")


if __name__ == "__main__":
    unittest.main()
