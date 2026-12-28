/**
 * Ranking rules, kept apart from the page so they can be tested with `node --test`.
 *
 * Default order: by weighted score, or by the old hand-typed order, depending on
 * `ranking.basis` in data/framework.json ("score" or "hand").
 * Your own ranks are "pins": only companies you moved are saved. Everything else
 * follows the default order, so changes to the data show up right away.
 */

export function defaultOrder(companies, basis = "score") {
  const byHand = (a, b) => (a.handRank ?? Infinity) - (b.handRank ?? Infinity) || a.name.localeCompare(b.name);
  const compare = basis === "hand" ? byHand : (a, b) => b.weighted - a.weighted || byHand(a, b);
  return [...companies].sort(compare).map((c) => c.id);
}

/** Put pinned companies at their rank and let the rest fill the gaps in order. */
export function applyPins(order, pins) {
  const known = new Set(order);
  const slots = new Array(order.length).fill(null);
  const pinned = Object.entries(pins)
    .filter(([id]) => known.has(id))
    .sort((a, b) => a[1] - b[1]);
  for (const [id, rank] of pinned) {
    let i = Math.min(Math.max(1, Math.round(rank)), order.length) - 1;
    while (i < slots.length && slots[i]) i += 1;
    if (i === slots.length) i = slots.lastIndexOf(null);
    slots[i] = id;
  }
  const placed = new Set(pinned.map(([id]) => id));
  const rest = order.filter((id) => !placed.has(id));
  return slots.map((id) => id ?? rest.shift());
}

/** Move one company in the list on screen. Returns the new pins. */
export function moveTo(current, pins, id, target) {
  if (!current.includes(id)) return pins;
  const next = current.filter((x) => x !== id);
  next.splice(Math.min(Math.max(1, Math.round(target)), current.length) - 1, 0, id);
  const moved = {};
  next.forEach((x, i) => {
    if (x === id || x in pins) moved[x] = i + 1;
  });
  return moved;
}

/** Every order the old page could have saved by itself, without anyone moving a row. */
export function untouchedOrders(versions) {
  const orders = [];
  for (let mask = 1; mask < 1 << versions.length; mask += 1) {
    let saved = {};
    versions.forEach((version, v) => {
      if (!(mask & (1 << v))) return;
      const names = Object.fromEntries(version.map((c) => [c.id, c.name]));
      const ranked = version
        .map((c, i) => ({ id: c.id, rank: saved[c.id] ?? i + 1 }))
        .sort((a, b) => a.rank - b.rank || names[a.id].localeCompare(names[b.id]));
      saved = Object.fromEntries(ranked.map((c, i) => [c.id, i + 1]));
    });
    orders.push(saved);
  }
  return orders;
}

/** Positions of a longest increasing run, used to find the fewest rows that moved. */
function keepsOrder(numbers) {
  const tails = [];
  const before = new Array(numbers.length).fill(-1);
  numbers.forEach((n, i) => {
    let lo = 0;
    let hi = tails.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (numbers[tails[mid]] < n) lo = mid + 1;
      else hi = mid;
    }
    before[i] = lo ? tails[lo - 1] : -1;
    tails[lo] = i;
  });
  const kept = new Set();
  for (let i = tails.at(-1) ?? -1; i >= 0; i = before[i]) kept.add(i);
  return kept;
}

/** The fewest companies that explain why `ids` differs from the expected order. */
function movedIn(ids, expected) {
  const kept = keepsOrder(ids.map((id) => expected[id]));
  return ids.filter((_, i) => !kept.has(i));
}

/**
 * The old page saved a rank for every company on the first visit, moved or not.
 * Compare that save with what the page would have saved by itself and keep only
 * the companies that were really moved, at the rank they were given.
 *
 * A row moved before a later batch was added also nudges many others by a place
 * or two against that batch. When a lot of rows seem to have moved, count only
 * those out of order within their own batch, or more than a few places away.
 */
export function pinsFromOldSave(saved, versions) {
  const ids = Object.keys(saved).sort((a, b) => saved[a] - saved[b]);
  let best = null;
  for (const order of untouchedOrders(versions)) {
    const shared = ids.filter((id) => id in order);
    const moved = movedIn(shared, order);
    const mismatch = moved.length + Math.abs(Object.keys(order).length - ids.length);
    if (!best || mismatch < best.mismatch) best = { mismatch, moved, order, shared };
  }
  if (!best) return {};
  let { moved } = best;
  if (moved.length > 10) {
    const batch = (id) => versions.findIndex((v) => v.some((c) => c.id === id));
    const real = new Set(moved.filter((id) => Math.abs(saved[id] - best.order[id]) > 5));
    versions.forEach((_, v) => {
      movedIn(best.shared.filter((id) => batch(id) === v), best.order).forEach((id) => real.add(id));
    });
    moved = [...real];
  }
  return Object.fromEntries(moved.map((id) => [id, saved[id]]));
}
