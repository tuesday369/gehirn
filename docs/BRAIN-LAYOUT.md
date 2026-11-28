# Brain layout (contract `brain-layout.v1`)

This page is the contract for where a neuron sits in the 3D brain view. The browser renderer and every other viewer that wants the same picture place a
neuron with the same formula, and every implementation proves it against the ten test points below (tolerance 1e-6). The formula is also
written as code in `tools/brain_layout_ref.py`; the golden file `tests/fixtures/brain-layout.v1.json` is generated from that code, and
`tests/test_w3d_scaffold.py` fails if this page, the code and the golden file drift apart.

The shape is computed, not loaded: no model file, no random numbers, no clock. The same data gives the same picture on every machine.

## Coordinates

* x = left (-) to right (+), y = down (-) to up (+), z = back (-) to front (+, the frontal pole). Unit 1 = half the brain length.
* Two hemispheres, each a squashed ball with the half axes `ax = 0.42` (width), `ay = 0.72` (height), `az = 1.00` (length). They are centred at
  `x = -(gap / 2 + ax)` (left, side 0) and `x = +(gap / 2 + ax)` (right, side 1) with a cleft `gap = 0.08` between them.
  (0.42 gives a width of 1.76 against a length of 2.00, close to a real brain; a wider ball would make the brain wider than long.)
* The underside is flattened: a height below `y = -0.45` is scaled by `0.6` (the part below the line only).
* Furrows: the surface is pushed in and out by 3.5 percent of its radius (`FURROW` in the code), following `f`, the mean of three fixed sine waves (see the code).

## Which neuron goes where

1. **Sort and depth.** The sort of a point (`s` in `data.json`) fixes how deep it lies, as a share `rho` of the way from the centre of its
   hemisphere to the surface: rule `r` 0.25, topic `t` 0.50, repo `g` 0.65, plan `p` 0.80, task `a` 0.90 to 0.98 (the cortex; the share grows with the
   index in its group). The centre file `m` sits in the middle (x = y = z = 0; several are lined up along x in steps of 0.02).
2. **Sector.** There are eight sectors, `sector = 2 * lobe + side`, lobe 0 frontal, 1 parietal, 2 temporal, 3 occipital, side 0 left, 1 right.
   The topic (field `b`) of a point is looked up in the list `bereiche` of `data.json`: the n-th entry (counting from 0) gives sector `n mod 8`.
   A point whose topic is not in the list goes to the occipital lobe, the side from the parity of its index (so they spread over both sides).
   Each lobe is a window of angles (`psi` from the frontal pole, `chi` around the front-back axis: 0 up, pi/2 sideways, pi down), listed in the code.
3. **Place inside a sector.** The points of the same sector and the same sort are put in order by the hex digest of `sha256(id)` (UTF-8). A point's
   index is its place in that order, `count` the size of the group. Then `place(sort, sector, index, count)` gives x, y, z: `psi` runs linearly with
   `(index + 0.5) / count`, `chi` runs with the golden-ratio sequence `((index + 0.5) * 0.6180339887498949) mod 1`. A new point therefore moves
   only its neighbours in the same sector and sort.
4. **Groups.** A group is the pair (sort, sector); the centre files `m` form one group across all sectors. For a point whose topic is not in `bereiche`,
   the index that picks its side is its place among the points of the same sort with an unknown topic, in sha256 order. The browser code and
   `layout_all` in `tools/brain_layout_ref.py` do exactly this; every other implementation must do it too.

No point may lie in the cleft: every point except the centre file has `|x| >= 0.02` (the code and the tests check it on 2000 generated points).

## The ten test points

| # | name | sort | sector | index / count | x | y | z |
|---|---|---|---|---|---|---|---|
| 1 | centre | m | 0 | 0 / 1 | 0.000000 | 0.000000 | 0.000000 |
| 2 | rule-core | r | 0 | 0 / 1 | -0.475863 | 0.097868 | 0.206213 |
| 3 | topic-frontal-right | t | 1 | 0 / 3 | 0.478989 | 0.117152 | 0.487722 |
| 4 | repo-parietal-left | g | 2 | 1 / 4 | -0.718712 | 0.151398 | 0.154665 |
| 5 | plan-temporal-right | p | 5 | 0 / 2 | 0.743052 | -0.226581 | 0.267966 |
| 6 | task-frontal-left-first | a | 0 | 0 / 5 | -0.489193 | 0.180105 | 0.902868 |
| 7 | task-frontal-right-last | a | 1 | 4 / 5 | 0.735831 | -0.292718 | 0.588148 |
| 8 | task-temporal-left-mid | a | 4 | 2 / 7 | -0.729239 | -0.435995 | 0.227533 |
| 9 | task-occipital-right-alone | a | 7 | 0 / 1 | 0.530045 | 0.432139 | -0.680046 |
| 10 | task-parietal-left-of-nine | a | 2 | 3 / 9 | -0.260252 | 0.548444 | 0.201563 |

Order check (sha256 rank): the ids `a000000000004, a000000000002, a000000000001, a000000000003` come out as
`a000000000001, a000000000003, a000000000002, a000000000004`.

## What an implementation must show

* the ten points to 1e-6 (the golden file has the exact numbers and the constants);
* the same result when the input points arrive in another order;
* no point in the cleft, and rings that lie deeper for rule, topic, repo and plan than for a task.

Not part of this version of the contract: an extra temporal bulge and the furrow lines as separate geometry (a renderer may
draw them; the neurons' places do not depend on them).
