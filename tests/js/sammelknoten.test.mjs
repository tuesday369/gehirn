// SPDX-License-Identifier: AGPL-3.0-or-later
// Tests of the pure collective-node functions of gehirn/static/brain3d.js (GH3b / A63). Started from Python (tests/test_sammelknoten.py).
//
// WHAT: `sammelPoints` (the node as a neuron at the centre of its members, numbers refused when they cannot be true), `hiddenMembers`
//       (folded: members hidden; unfolded: members shown, the node stays; a node the page refused folds nothing) and `hiddenByFold`
//       (a folded task shows again for a search of 2+ letters or a line-type filter, and for nothing else).
// USAGE:  node --test tests/js/sammelknoten.test.mjs     (Python pins the NUMBER of tests: 4)
import test from "node:test";
import assert from "node:assert/strict";
import * as B from "../../gehirn/static/brain3d.js";

const K1 = "k0123456789ab", K2 = "kffffffffffff";
const member = (i, sg) => Object.assign({ id: "a" + String(i).padStart(12, "0"), s: "a", b: "ops", n: "task " + i }, sg ? { sg } : {});
const layoutOf = (pts) => ({
  pos: new Map(pts.map((p, i) => [p.id, [i, 2 * i, -i]])),
  sector: new Map(pts.map((p) => [p.id, 3])),
});

test("sammelPoints: a node sits at the centre of its members and refuses numbers that cannot be true", () => {
  const pts = [member(1, K1), member(2, K1), member(3, K1), member(4), member(5, "k1111111111aa"), member(6, "k2222222222bb")];  // the last two DO have members: only their numbers refuse them
  const layout = layoutOf(pts);
  const groups = [
    { id: K1, b: "ops", n: 3, a: 2, x: 1 },
    { id: "bad-id", b: "ops", n: 3, a: 1, x: 0 },  // id of another shape: refused
    { id: K2, b: "ops", n: 3, a: 1, x: 0 },  // no member carries this id: refused
    { id: "k1111111111aa", b: "ops", n: 3, a: 3, x: 2 },  // active + blocked more than all: refused
    { id: "k2222222222bb", b: "ops", n: -1, a: 0, x: 0 },  // negative: refused
  ];
  const out = B.sammelPoints(groups, pts, layout, () => "name");
  assert.equal(out.length, 1);
  const [one] = out;
  assert.equal(one.point.id, K1);
  assert.deepEqual(one.point.sam, { n: 3, a: 2, x: 1 });
  assert.equal(one.point.s, "a");
  assert.equal(one.point.n, "name");
  assert.deepEqual(one.pos, [1, 2, -1]);  // the mean of [0,0,0] [1,2,-1] [2,4,-2]
  assert.equal(one.sector, 3);
  assert.deepEqual(B.sammelPoints(undefined, pts, layout, () => "x"), []);  // old data without the key: nothing happens
});

test("hiddenMembers: folded hides the members of the node, unfolded shows them, loose points stay", () => {
  const pts = [member(1, K1), member(2, K1), member(3, K2), member(4)];
  const folded = B.hiddenMembers(pts, new Set());
  assert.deepEqual([...folded].sort(), [pts[0].id, pts[1].id, pts[2].id].sort());
  assert.equal(folded.has(pts[3].id), false);
  const open = B.hiddenMembers(pts, new Set([K1]));  // the twin: unfolding K1 MUST show its members and keep K2 folded
  assert.deepEqual([...open], [pts[2].id]);
  assert.equal(B.hiddenMembers(pts, new Set(["k0000000000zz"])).size, 3);  // an unknown group in the open set changes nothing
});

test("hiddenMembers: a node the page refused folds nothing, so its tasks never vanish for good", () => {
  const pts = [member(1, K1), member(2, K2), member(3)];
  const known = new Set([K1]);  // K2 was refused by sammelPoints: no node stands for it
  assert.deepEqual([...B.hiddenMembers(pts, new Set(), known)], [pts[0].id]);  // the twin: K1 IS known and folds its task
  assert.equal(B.hiddenMembers(pts, new Set(), new Set()).size, 0);
});

test("sammelPoints: a group listed twice makes ONE node; hiddenByFold lets a search or a line-type filter reach folded tasks", () => {
  const pts = [member(1, K1), member(2, K1)];
  const twice = B.sammelPoints([{ id: K1, b: "ops", n: 2, a: 1, x: 0 }, { id: K1, b: "ops", n: 2, a: 2, x: 0 }], pts, layoutOf(pts), () => "name");
  assert.equal(twice.length, 1);
  assert.equal(twice[0].point.sam.a, 1);  // the first one counts
  const folded = B.hiddenMembers(pts, new Set(), new Set([K1]));
  assert.equal(B.hiddenByFold(pts[0], folded, "", ""), true);  // no search, no filter: hidden
  assert.equal(B.hiddenByFold(pts[0], folded, " a ", ""), true);  // one letter is no search (the same rule as matchesText)
  assert.equal(B.hiddenByFold(pts[0], folded, "ta", ""), false);  // the twin: two letters look for it
  assert.equal(B.hiddenByFold(pts[0], folded, "", "builds-on"), false);  // a line-type filter looks for tasks with such lines
  assert.equal(B.hiddenByFold(member(9), folded, "", ""), false);  // a loose task is never hidden by a fold
});
