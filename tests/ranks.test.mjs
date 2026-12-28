// Run with: node --test   (no packages needed)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { applyPins, defaultOrder, moveTo, pinsFromOldSave, untouchedOrders } from "../ranks.js";

const read = (f) => JSON.parse(readFileSync(new URL(`../data/${f}`, import.meta.url), "utf8"));
const old = read("old-default-ranks.json");
const versions = old.versions.map((ids) => ids.map((id) => ({ id, name: old.names[id] })));
const asSave = (ids) => Object.fromEntries(ids.map((id, i) => [id, i + 1]));
const { companies } = read("companies.json");
const framework = read("framework.json");

test("page order matches the rank in the file", () => {
  const total = framework.pillars.reduce((s, p) => s + p.weight, 0);
  const scored = companies.map((c) => ({
    ...c,
    weighted: Math.round((framework.pillars.reduce((s, p) => s + c.scores[p.id] * p.weight, 0) / (total * 10)) * 1000) / 10,
  }));
  const inFile = [...companies].sort((a, b) => a.rank - b.rank).map((c) => c.id);
  assert.deepEqual(defaultOrder(scored, framework.ranking.basis), inFile);
  assert.equal(inFile.indexOf("fcnca") + 1, 4);
});

test("equal scores fall back to the hand order, then the name", () => {
  const list = [
    { id: "a", name: "A", weighted: 80, handRank: 2 },
    { id: "b", name: "B", weighted: 80, handRank: 1 },
    { id: "c", name: "C", weighted: 90, handRank: 3 },
  ];
  assert.deepEqual(defaultOrder(list, "score"), ["c", "b", "a"]);
  assert.deepEqual(defaultOrder(list, "hand"), ["b", "a", "c"]);
});

test("a pinned company keeps its rank when the default order changes", () => {
  assert.deepEqual(applyPins(["a", "b", "c", "d"], { d: 2 }), ["a", "d", "b", "c"]);
  assert.deepEqual(applyPins(["c", "b", "a", "d"], { d: 2 }), ["c", "d", "b", "a"]);
});

test("pins survive clashes, removed companies and a shorter list", () => {
  assert.deepEqual(applyPins(["a", "b", "c"], { c: 1, b: 1, gone: 2 }).sort(), ["a", "b", "c"]);
  assert.deepEqual(applyPins(["a", "b"], { a: 9 }), ["b", "a"]);
});

test("moving a row saves that company only, and earlier moves shift with the list", () => {
  const order = ["a", "b", "c", "d"];
  const first = moveTo(order, {}, "d", 1);
  assert.deepEqual(first, { d: 1 });
  const shown = applyPins(order, first);
  const second = moveTo(shown, first, "c", 1);
  assert.deepEqual(second, { c: 1, d: 2 });
  assert.deepEqual(applyPins(order, second), ["c", "d", "a", "b"]);
});

test("an old save nobody edited leaves no pins, whichever versions were visited", () => {
  assert.equal(untouchedOrders(versions).length, 31);
  for (const save of untouchedOrders(versions)) assert.deepEqual(pinsFromOldSave(save, versions), {});
});

test("ranks set by hand in the old page are kept at the rank they were given", () => {
  const ids = [...old.versions.at(-1)];
  const move = (id, rank) => {
    ids.splice(ids.indexOf(id), 1);
    ids.splice(rank - 1, 0, id);
  };
  move("dhr", 30);
  move("tyl", 5);
  assert.deepEqual(pinsFromOldSave(asSave(ids), versions), { tyl: 5, dhr: 31 });
});

test("a move made before later companies were added is still found", () => {
  // Visit the first version, move one row, then open the last version.
  const first = [...old.versions[0]];
  const id = first.pop();
  first.splice(1, 0, id);
  const saved = asSave(first);
  const merged = versions
    .at(-1)
    .map((c, i) => ({ ...c, rank: saved[c.id] ?? i + 1 }))
    .sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name));
  assert.deepEqual(Object.keys(pinsFromOldSave(asSave(merged.map((c) => c.id)), versions)), [id]);
});
