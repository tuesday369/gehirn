# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the 3D renderer: every mutant must turn at least one check red; the unchanged copy must be green.

WHAT: for each mutant it copies the working tree (without .git) to a temp folder, replaces ONE piece of text in ONE file (the hit count of the
      old text is 1 before and 0 after: a mutant that changes nothing is an error), and runs the checks that must catch it: the node checks, the
      Python render tests, or (with --browser) the browser probe. Exit 0 only when the baseline is green and every mutant is red.
WHY SO: "green" counts only when the test has been seen red. The mutants are the ones the plan names (cleft check off, Math.random without a seed,
        topic ignored, wrong pin, privacy view leaks a name into the list) plus the ones that guard the other claims (picking, LOD, i18n key, governor,
        evidence words, sha256, shell, markup rule).
USAGE:  python3 -m tests.mutation_probe_render [--browser] [--only NAME] [--json FILE]
PITFALLS: --browser needs Chrome and takes about two minutes per browser mutant; without it those mutants are listed as "browser (skipped)" and
          the run is NOT complete. Hits are counted on the text of the file, so an edit of the source that changes a mutant's anchor text turns the
          run red with "anchor not found" -- adjust the mutant, do not drop it.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = "gehirn/static/brain3d.js"
NODE = ("node", "tests/brain3d_node_test.mjs")
PY_RENDER = (sys.executable, "-m", "unittest", "tests.test_w3d_render")
PY_PINS = (sys.executable, "-m", "unittest", "tests.test_w3d_render.TestVendoredThree")
PY_RULES = (sys.executable, "-m", "unittest", "tests.test_w3d_render.TestSourceRules")
BROWSER = (sys.executable, "tools/brain3d_probe.py", "--only", "demo", "--shots", "{shots}", "--json", "{json}")

# (name, file, old text, new text, how to catch it)
MUTANTS = [
    ("cleft check off: the hemispheres touch (gap removed)", JS, "sx * (L.GAP / 2 + L.AX + rho * lat)", "sx * (L.AX + rho * lat)", "node"),
    ("Math.random without a seed in the order of the neurons", JS, "keyed.sort((p, q) => (p[0] < q[0] ? -1 : p[0] > q[0] ? 1 : 0));", "keyed.sort(() => Math.random() - 0.5);", "node"),
    ("topic ignored: every point goes to the occipital lobe", JS, "if (i >= 0) { return i % 8; }", "if (false) { return i % 8; }", "node"),
    ("pin wrong: the vendored three.module.js is not served", "gehirn/boards.py", 'THREE_MODULE_SHA256 = "c8211c69', 'THREE_MODULE_SHA256 = "c8211c68', "pins"),
    ("privacy view leaks the real name into the list (DOM)", JS, "r.open.textContent = displayName(p, neutral, privacy);", "r.open.textContent = String(p.n);", "browser"),
    ("privacy door ignores the switch (pure)", JS, 'return privacy ? (neutral.get(p.id) || "Point") : String(p.n); }', "return String(p.n); }", "node"),
    ("picking: no radius check (the whole grid cell hits)", JS, "if (d > it.r) { continue; }", "if (d > it.r + 1e9) { continue; }", "node"),
    ("hit area shrinks below 24 px", JS, "export const HIT_MIN_PX = 24;", "export const HIT_MIN_PX = 8;", "node"),
    ("level of detail off: big graphs draw every line", JS, "if (visible.length > LOD.LINES_ABOVE && !opts.allLines) {", "if (false) {", "node"),
    ("sha256 wrong by one in the round sum", JS, "const t2 = (S0 + maj) >>> 0;", "const t2 = (S0 + maj + 1) >>> 0;", "node"),
    ("German text of a key removed", JS, '"reset": "Ansicht zurücksetzen", ', "", "node"),
    ("German placeholder dropped", JS, '"count": "{n} von {total} Neuronen aufgelistet"', '"count": "{n} Neuronen aufgelistet"', "node"),
    ("frame-budget governor never lowers the quality", JS, "if (p95 > this.limitMs) {", "if (false) {", "node"),
    ("evidence: a seen red probe is not 'proven'", JS, 'if (redProbe === "seen") { return { code: "proven"', 'if (redProbe === "unseen") { return { code: "proven"', "node"),
    ("shell sunk into the brain (neurons stick out): hull floor 0.9", JS, "LATERAL: 0.045, FLOOR: 1.03,", "LATERAL: 0.045, FLOOR: 0.9,", "node"),
    # nr75-web3d-a2: the drawn brain
    ("inner faces round again (a wedge instead of the cleft)", JS, "MEDIAL: 0.42, MEDIAL_K: 3, EDGE_K: 3,", "MEDIAL: 1, MEDIAL_K: 1, EDGE_K: 1,", "node"),
    ("a wide round shoulder again (deep V-notch on top, R3)", JS, "const across = 1 - Math.pow(1 - Math.abs(Math.sin(chi)), FORM.EDGE_K),", "const across = smooth01(0.35, 0.85, Math.abs(Math.sin(chi))) * Math.abs(Math.sin(chi)),", "node"),
    ("the drawn underside flatter than the contract (neurons could stick out)", JS, "HULL_FLAT_K: 0.8,", "HULL_FLAT_K: 0.4,", "node"),
    ("the home view no longer centres the installation", JS, "t = [t[0], t[1] - shift, t[2]];", "t = [t[0], t[1], t[2]];", "node"),
    ("hemispheres reach across the cleft", JS, "const off = Math.max(L.AX * s * lat, 0.004 - (L.GAP / 2 + L.AX));", "const off = L.AX * s * lat * 1.15;", "node"),
    ("no furrows (major sulci depth 0)", JS, "MAJOR: Object.freeze([3.9, 0.13, 0.065])", "MAJOR: Object.freeze([3.9, 0.13, 0])", "node"),
    ("no Sylvian fissure", JS, "SYLVIAN: 0.1, CENTRAL", "SYLVIAN: 0, CENTRAL", "node"),
    ("no temporal lobe", JS, "TEMPORAL: 0.09, HANG: 0.12,", "TEMPORAL: 0, HANG: 0,", "node"),
    ("the temporal lobes do not hang (front view: a box with a flat bottom)", JS, "HANG: 0.12,", "HANG: 0,", "node"),
    ("cerebellum without folia", JS, "FOLIA: 44,", "FOLIA: 0,", "node"),
    ("furrow noise seeded by Math.random", JS, "const NOISE = makeNoise(FORM.SEED);", "const NOISE = makeNoise(Math.floor(Math.random() * 1e9));", "node"),
    ("arcs bend out of the brain", JS, "const T = FORM.TARGET, k = 1 - bend;", "const T = FORM.TARGET, k = 1 + bend;", "node"),
    ("firing limiter lets every pulse through", JS, "if (this.starts.length >= this.max) { return false; }", "", "node"),
    ("labels may overlap each other", JS, "const free = (b) => !hitsOrb(b) && placed.every(", "const free = (b) => !hitsOrb(b) || placed.every(", "node"),
    ("labels may cover other neurons", JS, "obstacles.some((o) => o.id !== b.id && Math.hypot(", "obstacles.some((o) => false && Math.hypot(", "node"),
    ("home view not fitted to the brain (search inverted)", JS, "if (fits(mid)) { hi = mid; } else { lo = mid; }", "if (fits(mid)) { lo = mid; } else { hi = mid; }", "node"),
    ("detail sheet covers the brain again (canvas keeps its height)", JS, ".b3-view.b3-has-panel canvas{height:54%}", ".b3-view.b3-has-panel canvas{height:100%}", "browser"),
    ("the 3D view no longer pauses the flat graph", JS, 'window.dispatchEvent(new CustomEvent("gehirn:view3d", { detail: { on } }));', "", "rules"),
    # nr75-web3d-h: the hologram style
    ("front wedge back: the poles keep the A2 inner face", JS, "along = 1 - Math.pow(1 - Math.pow(sp, FORM.MEDIAL), FORM.MEDIAL_K);", "along = sp;", "node"),
    ("black-and-white mode loses its precedence over the hologram", JS, 'export function styleFor(chosen, bw) { return bw ? "classic"', 'export function styleFor(chosen, bw) { return false ? "classic"', "node"),
    ("the hologram becomes the default style (pure)", JS, 'chosen === "holo" ? "holo" : "classic"; }', 'chosen === "classic" ? "classic" : "holo"; }', "node"),
    ("pixel ratio not capped on phones", JS, "Math.min(dpr > 0 ? dpr : 1, mobile ? 1.5 : 2)", "Math.min(dpr > 0 ? dpr : 1, 3)", "node"),
    ("a failed gate is not red in the hologram", JS, 'g.result === "fail")) { return "fail"; }', 'g.result === "failed")) { return "fail"; }', "node"),
    ("the knowledge graph sits inside the brain", JS, "HALO: Object.freeze({ RX: 1.45, RZ: 1.7,", "HALO: Object.freeze({ RX: 0.5, RZ: 0.6,", "node"),
    ("the fibre bundle ends beside the light column", JS, "const end = [0.6 * C.R * Math.cos(a), C.TOP,", "const end = [0.3 + 0.6 * C.R * Math.cos(a), C.TOP,", "node"),
    ("the rings jump after a pause", JS, "Math.min(Math.max(dtMs, 0), 50)", "Math.max(dtMs, 0)", "node"),
    ("the rings turn under reduced motion", JS, "return still ? phase :", "return false ? phase :", "node"),
    ("thick comets again", JS, "SPARK: Object.freeze({ HOLO: 0.012,", "SPARK: Object.freeze({ HOLO: 0.04,", "node"),
    ("knowledge-graph names may sit on the brain (inside test always false)", JS, "< -pad * Math.hypot(b[0] - a[0], b[1] - a[1])) { return false; }", "< 1e18) { return false; }", "node"),
    # an unused uniform of different precision is dropped by the compiler (first try of this mutant: not caught, the shader still linked); the
    # mutant now breaks the point shader where it is used -- the neurons vanish without an exception, like the real bug of round 2
    ("a point shader that does not build (draws nothing, throws nothing)", JS, "  float halo = (0.3 + 0.7 * act) * exp(", "  float halo = (0.3 + 0.7 * act + uMid) * exp(", "browser"),
    ("the view starts in the immersive mode (DOM)", JS, 'let chosenStyle = "classic", style', 'let chosenStyle = "holo", style', "browser"),
    ("the switch 'Animations off' does nothing", JS, "const still = () => motionOff || reduced();", "const still = () => reduced();", "browser"),
    ("a change of the system setting during the session is not followed", JS, 'if (motionQuery && motionQuery.addEventListener) { motionQuery.addEventListener("change", applyMotion); }', "", "browser"),
    ("privacy view leaks a topic name into the knowledge-graph labels", JS, '(privacy ? tr("topic.n", { n: areas.indexOf(h.area) + 1 }) : (areaLabel.get(h.area) || String(h.area)))', '(areaLabel.get(h.area) || String(h.area))', "browser"),
    ("no glass HUD on the side boards", JS, ",body.b3-on.b3-holo .gh-board,body.b3-on.b3-holo section.ww{background:linear-gradient", ",body.b3-on.b3-holo .gh-none,body.b3-on.b3-holo section.ww{background:linear-gradient", "browser"),
    ("markup rule: innerHTML in the view", JS, 'tip.textContent = ""; tip.hidden = true; hover = null;', 'tip.innerHTML = ""; tip.hidden = true; hover = null;', "rules"),
]


def run(cmd, cwd, timeout=600):
    out = subprocess.run(list(cmd), cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    return out.returncode, (out.stdout + out.stderr)


def copy_tree(dest):
    shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".plan-aktiv"))


def node_cases(work):
    """The Python test builds the cases file; the node script reads it. Same file as in tests/test_w3d_render.py."""
    sys.path.insert(0, str(work))
    from tests import test_w3d_render as t  # noqa: E402
    ref = t.load_ref()
    path = Path(work) / "cases.json"
    path.write_text(json.dumps(t.full_cases(ref)), encoding="utf-8")
    return path


def check(kind, work, cases, shots):
    if kind == "node":
        code, text = run(NODE + (str(cases),), work)
    elif kind == "pins":
        code, text = run(PY_PINS, work)
    elif kind == "rules":
        code, text = run(PY_RULES, work)
    elif kind == "python":
        code, text = run(PY_RENDER, work)
    elif kind == "browser":
        jf = Path(work) / "probe.json"
        code, text = run([a.format(shots=shots, json=jf) for a in BROWSER], work, timeout=900)
        if jf.exists():
            rows = json.loads(jf.read_text())
            code = 0 if all(r["passed"] == r["total"] for r in rows) else 1
    else:
        raise ValueError(kind)
    return code, text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--only", default=None)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    results, bad = [], 0
    base = Path(tempfile.mkdtemp(prefix="b3-mut-base-")) / "w"
    copy_tree(base)
    cases = node_cases(base)
    shots = tempfile.mkdtemp(prefix="b3-mut-shots-")
    kinds = ["node", "pins", "rules"] + (["browser"] if args.browser else [])
    for kind in kinds:
        code, text = check(kind, base, cases, shots)
        print("BASELINE %-8s exit=%d" % (kind, code), flush=True)
        if code != 0:
            print(text[-800:])
            bad += 1
    for name, rel, old, new, kind in MUTANTS:
        if args.only and args.only not in name:
            continue
        if kind == "browser" and not args.browser:
            results.append({"name": name, "status": "browser (skipped)"})
            print("MUTANT %-62s browser (skipped)" % name, flush=True)
            bad += 1
            continue
        work = Path(tempfile.mkdtemp(prefix="b3-mut-")) / "w"
        copy_tree(work)
        path = work / rel
        text = path.read_text(encoding="utf-8")
        before = text.count(old)
        if before != 1:
            print("MUTANT %-62s anchor not found (hits %d)" % (name, before))
            bad += 1
            continue
        path.write_text(text.replace(old, new), encoding="utf-8")
        after = path.read_text(encoding="utf-8").count(old)
        shots_m = tempfile.mkdtemp(prefix="b3-mut-shots-")
        code, out = check(kind, work, cases, shots_m)
        red = code != 0
        results.append({"name": name, "hits_before": before, "hits_after": after, "red": red})
        print("MUTANT %-62s hits %d -> %d  %s" % (name, before, after, "RED (caught)" if red and after == 0 else "NOT CAUGHT"), flush=True)
        if not red or after != 0:
            bad += 1
            print(out[-600:])
        shutil.rmtree(work.parent, ignore_errors=True)
    caught = sum(1 for r in results if r.get("red"))
    print("MUTANTS %d of %d red, baseline problems/uncaught: %d" % (caught, len(results), bad))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    shutil.rmtree(base.parent, ignore_errors=True)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
