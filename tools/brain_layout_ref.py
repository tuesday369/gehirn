# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reference implementation of the brain layout contract (docs/BRAIN-LAYOUT.md) and generator of its golden file.

WHAT: `place(sort, sector, index, count)` returns the (x, y, z) of one neuron; `sector_of(area, areas, rank)` maps a data.json area to one of
      the eight sectors; `rank_in_group(ids)` orders point ids by sha256. `python3 tools/brain_layout_ref.py` prints the golden JSON.
WHY SO: the layout is a contract, not only a piece of JavaScript. The browser renderer and any other viewer must put the same
        neuron at the same place; this file is the one place where the formula is written as code, and the golden file
        tests/fixtures/brain-layout.v1.json is what every implementation is compared against (1e-6).
USAGE:  python3 tools/brain_layout_ref.py            print the golden file
        python3 tools/brain_layout_ref.py --check    exit 1 if tests/fixtures/brain-layout.v1.json differs from the formula
PITFALLS: constants here and in docs/BRAIN-LAYOUT.md must stay equal (tests/test_w3d_scaffold.py compares the numbers in the page with the code).
          Pure math (sin, cos, sqrt), no random numbers, no clock: the same input gives the same place on every machine.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

GOLDEN = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "brain-layout.v1.json"
GAP = 0.08  # width of the cleft between the halves (unit 1 = half the brain length)
AX, AY, AZ = 0.42, 0.72, 1.00  # half axes of one hemisphere: x (width), y (height), z (length)
FLAT_Y, FLAT_K = -0.45, 0.6  # below this height the underside is flattened: the part below is scaled by FLAT_K
FURROW = 0.035  # relative depth of the furrows
RHO = {"r": 0.25, "t": 0.50, "g": 0.65, "p": 0.80}  # depth of the rings 1..4 as a share of the surface; the tasks (ring 5) use CORTEX
CORTEX = (0.90, 0.98)  # the tasks lie in the cortex layer, spread by their index
GOLDEN_FRACTION = 0.6180339887498949
# lobe -> (psi0, psi1, chi0, chi1): psi = angle from the frontal pole (+z), chi = angle around the z axis, 0 = up, pi/2 = lateral, pi = down
LOBES = (
    (0.20, 1.00, -0.30 * math.pi, 0.95 * math.pi),  # 0 frontal
    (1.00, 1.90, -0.30 * math.pi, 0.45 * math.pi),  # 1 parietal
    (1.00, 1.90, 0.50 * math.pi, 0.95 * math.pi),   # 2 temporal
    (1.90, 2.90, -0.30 * math.pi, 0.95 * math.pi),  # 3 occipital
)
OTHER_LOBE = 3  # an area that is not in the list of areas goes to the occipital lobe


def sector_of(area, areas, rank=0):
    """Sector 0..7 = 2 * lobe + hemisphere (0 left, 1 right). Area number i of the list -> sector i mod 8; an unknown area -> occipital,
    the hemisphere from the parity of the point's rank (so such points spread over both sides)."""
    if area in areas:
        return areas.index(area) % 8
    return 2 * OTHER_LOBE + rank % 2


def rank_in_group(ids):
    """The ids ordered by the hex digest of sha256(id as UTF-8): same ids, same order, whatever the order they arrive in."""
    return sorted(ids, key=lambda i: hashlib.sha256(i.encode("utf-8")).hexdigest())


def _furrow(psi, chi):
    return (math.sin(5 * psi + 0.7 * chi) + math.sin(3 * chi - 2 * psi + 1.3) + math.sin(7 * psi - 2 * chi + 0.4)) / 3


def place(sort, sector, index, count):
    """(x, y, z) of the neuron with number `index` (0-based, by sha256 rank) of `count` in this sector and sort ('m','r','t','g','p','a')."""
    if sort == "m":  # the centre file: the middle of the brain; several are lined up along x
        return (round((index - (count - 1) / 2) * 0.02, 9), 0.0, 0.0)
    lobe, side = divmod(sector, 2)
    sx = 1 if side else -1
    psi0, psi1, chi0, chi1 = LOBES[lobe]
    frac = (index + 0.5) / count
    psi = psi0 + (psi1 - psi0) * frac
    chi = chi0 + (chi1 - chi0) * (((index + 0.5) * GOLDEN_FRACTION) % 1.0)
    rho = RHO[sort] if sort in RHO else CORTEX[0] + (CORTEX[1] - CORTEX[0]) * frac
    k = 1 + FURROW * _furrow(psi, chi)
    lat = AX * math.sin(psi) * math.sin(chi) * k  # sideways, positive = outward
    up = AY * math.sin(psi) * math.cos(chi) * k
    front = AZ * math.cos(psi) * k
    if up < FLAT_Y:
        up = FLAT_Y + (up - FLAT_Y) * FLAT_K
    return (round(sx * (GAP / 2 + AX + rho * lat), 9), round(rho * up, 9), round(rho * front, 9))


TEST_POINTS = (  # (name, sort, sector, index, count) -- the ten fixed test points of the contract
    ("centre", "m", 0, 0, 1),
    ("rule-core", "r", 0, 0, 1),
    ("topic-frontal-right", "t", 1, 0, 3),
    ("repo-parietal-left", "g", 2, 1, 4),
    ("plan-temporal-right", "p", 5, 0, 2),
    ("task-frontal-left-first", "a", 0, 0, 5),
    ("task-frontal-right-last", "a", 1, 4, 5),
    ("task-temporal-left-mid", "a", 4, 2, 7),
    ("task-occipital-right-alone", "a", 7, 0, 1),
    ("task-parietal-left-of-nine", "a", 2, 3, 9),
)


def golden():
    return {"v": 1, "constants": {"gap": GAP, "half_axes": [AX, AY, AZ], "flat": [FLAT_Y, FLAT_K], "furrow": FURROW, "rho": RHO,
                                  "cortex": list(CORTEX), "tolerance": 1e-6},
            "points": [{"name": n, "sort": s, "sector": sec, "index": i, "count": c, "xyz": list(place(s, sec, i, c))}
                       for n, s, sec, i, c in TEST_POINTS],
            "rank": {"ids": ["a000000000001", "a000000000002", "a000000000003", "a000000000004"],
                     "ordered": rank_in_group(["a000000000004", "a000000000002", "a000000000001", "a000000000003"])}}


def layout_all(points, areas):
    """Places for a whole data set: `points` = [{"id", "s", "b"}], `areas` = list of topic slugs. Returns {id: ((x, y, z), sector)}.

    The glue the contract page leaves open (the browser renderer, tests/test_w3d_render.py and the Android app must agree on it): groups are
    (sort, sector); the centre file ('m') forms ONE group for every sector; a point whose topic is not in `areas` takes the `rank` of `sector_of`
    from its place among the unknown-topic points OF THE SAME SORT in sha256 order (so they spread over both occipital hemispheres)."""
    unknown_rank = {}
    by_sort = {}
    for p in points:
        if p["s"] != "m" and p["b"] not in areas:
            by_sort.setdefault(p["s"], []).append(p["id"])
    for ids in by_sort.values():
        for i, pid in enumerate(rank_in_group(ids)):
            unknown_rank[pid] = i
    sector = {p["id"]: (0 if p["s"] == "m" else sector_of(p["b"], areas, unknown_rank.get(p["id"], 0))) for p in points}
    groups = {}
    for p in points:
        groups.setdefault((p["s"], sector[p["id"]]), []).append(p["id"])
    out = {}
    for (sort, sec), ids in groups.items():
        ordered = rank_in_group(ids)
        for i, pid in enumerate(ordered):
            out[pid] = (place(sort, sec, i, len(ordered)), sec)
    return out


def main(argv):
    text = json.dumps(golden(), indent=1, sort_keys=True) + "\n"
    if "--check" in argv:
        return 0 if GOLDEN.is_file() and GOLDEN.read_text(encoding="utf-8") == text else 1
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
