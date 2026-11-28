# SPDX-License-Identifier: AGPL-3.0-or-later
"""The language table of gehirn/static/gehirn.js (the 2D graph script): complete in both languages, and `tr` does what it says.

WHAT: reads the block between `// I18N-BEGIN` and `// I18N-END` of the script and runs it in node with a fake `window` / `document`:
      * every key exists in en AND de, not empty, same `{placeholders}`, no markup characters;
      * `tr(key, params)`: the language of the page (window.gehirnLang, else <html lang>, else English), English as fallback, the key itself as the last
        resort, one pass of substitution (a parameter that looks like a placeholder is not substituted again), prototype names are no keys;
      * the words for the sorts and the line types are the same as the ones the server writes into the legend (the catalog), in both languages.
WHY SO: the script cannot be loaded without a graph box, but its table can: the marker block is a closed piece of code (the same way the older node
        checks of this script take out their pure functions). A missing German row would show the key name on the page.
USAGE:  python3 -m unittest tests.test_i18n_gehirn_js -v
PITFALLS: node must be on PATH; without it the test FAILS (never skips).
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from gehirn import i18n_catalog as ic

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "gehirn" / "static" / "gehirn.js"
NODE_CHECKS = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[process.argv.length - 1], "utf8");
const i = src.indexOf("// I18N-BEGIN"), j = src.indexOf("// I18N-END");
if (i < 0 || j < i) { throw new Error("markers missing"); }
let lang = null, htmlLang = null;
const win = { get gehirnLang() { return lang; } };
const doc = { documentElement: { getAttribute: () => htmlLang } };
const f = new Function("window", "document", src.slice(i, j) + "; return { tr, sortName, aliveText, L10N, currentLang };")(win, doc);
const assert = require("assert");
let n = 0;
const ok = (a, b) => { assert.deepStrictEqual(a, b); n += 1; };
ok(Object.keys(f.L10N).sort(), ["de", "en"]);
ok(Object.keys(f.L10N.en).sort(), Object.keys(f.L10N.de).sort());
for (const key of Object.keys(f.L10N.en)) {
  const ph = (s) => (s.match(/\{[a-z]+\}/g) || []).sort();
  ok(ph(f.L10N.en[key]), ph(f.L10N.de[key]));
  assert.ok(f.L10N.en[key].length > 0 && f.L10N.de[key].length > 0, key);
  assert.ok(!/[<>]/.test(f.L10N.en[key] + f.L10N.de[key]), key);
  n += 2;
}
lang = "en"; ok(f.tr("docs.read", { n: "x" }), "Read file (x)");
lang = "de"; ok(f.tr("docs.read", { n: "x" }), "Datei lesen (x)");
lang = null; htmlLang = "de"; ok(f.tr("close"), "Auswahl schließen");   // no window.gehirnLang: the language of the page
lang = null; htmlLang = null; ok(f.tr("close"), "Close selection");
lang = "fr"; ok(f.tr("close"), "Close selection");                      // a foreign language shows English
lang = "__proto__"; ok(f.tr("close"), "Close selection");
lang = "de";
ok(f.tr("no.such.key"), "no.such.key");                                  // missing everywhere: the key itself
ok(f.tr("constructor"), "constructor");                                  // prototype names are no keys
ok(f.tr("__proto__"), "__proto__");
ok(f.tr("updated"), "Geändert {t}");                                     // a missing parameter stays visible
ok(f.tr("updated", { t: "{c}" }), "Geändert {c}");                       // one pass: a parameter is never substituted again
ok(f.tr("updated", { t: "<b>x</b>" }), "Geändert <b>x</b>");           // plain text; the script writes it with textContent
ok(f.sortName("a"), "Aufgabe");
ok(f.aliveText("none"), "keine Heartbeat-Zeile");
lang = "en"; ok(f.sortName("a"), "Task");
console.log(JSON.stringify({ asserts: n, en: f.L10N.en, de: f.L10N.de }));
"""


class TestGehirnJsTable(unittest.TestCase):
    def run_node(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required")
        r = subprocess.run([node, "-e", NODE_CHECKS, "--", str(SCRIPT)], capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin:/usr/local/bin"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_table_complete_and_tr_works(self):
        out = self.run_node()
        keys = len(out["en"])
        self.assertGreaterEqual(keys, 40)
        self.assertEqual(out["asserts"], 3 * keys + 17)  # 2 for the tables, 3 per key, 15 for tr  # N von M: every assertion of the node run was counted
        self.assertEqual(set(out["en"]), set(out["de"]))
        same = {k for k in out["en"] if out["en"][k] == out["de"][k]}
        self.assertEqual(same, {"commit", "sort.g", "sort.p"})  # German text copied from English (the three words that are the same in both)

    def test_words_agree_with_the_legend_of_the_server(self):
        out = self.run_node()
        for lang in ic.LANGS:
            for key, text in ic.CATALOG[lang].items():
                if key.startswith(("sort.", "line.")):
                    self.assertEqual(out[lang][key], text, (lang, key))
        self.assertEqual(len([k for k in out["en"] if k.startswith("line.")]), 7)  # every line type of graph.LINE_TYPES
        self.assertEqual(len([k for k in out["en"] if k.startswith("sort.")]), 6)

    def test_every_literal_text_of_the_panel_goes_through_tr(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(text.count("// I18N-END"), 1)
        outside = "\n".join(z for z in text.split("// I18N-END")[-1].split("\n") if not z.lstrip().startswith("//"))  # the script after the table, without comments
        for english in ("Close selection", "Updated ", "Linked documents", "Read file (", "No directly linked documents", "Dependencies & connections", "boards only",
                        "min ago", " degrees", "named ", "Idle", "In force"):
            self.assertNotIn('"%s' % english, outside, english)  # the English sentence lives in the table only
        self.assertGreaterEqual(len(re.findall(r"\btr\(", outside)), 20)  # twin: the script really calls tr


if __name__ == "__main__":
    unittest.main()
