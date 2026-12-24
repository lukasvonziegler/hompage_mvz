"use strict";

/* Places the photos of a gallery. Every photo keeps its shape and the order stays.

The page is a pile of blocks. A block is either a row, or a large plate with a
stack of one to three rows beside it. Sizes are calculated so that all edges of
a block line up. Galleries with only 4:3 photos follow a fixed cycle; for all
others a solver looks for the blocks that come closest to the same look. */

const STANDARD = 4 / 3;

// Areas and heights are in relation to the width of the page: 1 is a square across it.
const WIDE = {
  large: 0.333, small: 0.083,  // areas of large and small 4:3 plates in the fixed cycle
  maxHeight: 0.52, maxSingle: 0.5, maxRow: 5,
  stacks: [[1, 1], [1, 2], [2, 1], [2, 2], [1, 1, 1]],  // photos per row beside a large plate
};
const PHONE = {
  large: 0.75, small: 0.16,
  maxHeight: 1.3, maxSingle: 1.3, maxRow: 2,
  stacks: [[1, 1]],
};

// Returns { height, tiles: [{ x, y, width, height }] } in pixels, tiles in the order of the photos.
function arrangePhotos(ratios, { width, columnGap, rowGap, phone }) {
  const page = { ratios, columnGap: columnGap / width, rowGap: rowGap / width, ...(phone ? PHONE : WIDE) };
  const standard = ratios.every((ratio) => Math.abs(ratio / STANDARD - 1) < 0.01);
  const blocks = standard ? fixedCycle(ratios.length, phone) : solve(page);
  const tiles = [];
  let top = 0;
  for (const block of blocks) {
    const { height, places } = measure(block, page);
    for (const place of places) {
      tiles[place.index] = {
        x: place.x * width, y: top + place.y * width, width: place.width * width, height: place.height * width,
      };
    }
    top += height * width + rowGap;
  }
  return { height: Math.max(0, top - rowGap), tiles };
}

// --- Covers in the list of galleries ---

// Shares of the page width for a large and a small cover side by side, or for a
// large one alone (small is undefined). The large one gets about four times the
// area of the small one, and neither gets higher than half the page width.
function coverShares(large, small) {
  const limit = (ratio) => Math.min(1, 0.515 * ratio); // a little more than half, as the gap is not part of it
  if (small === undefined) return [limit(large)];
  const factor = 2.09 * Math.sqrt(large / small); // two thirds and one third if both are 4:3
  let first = Math.min(factor / (1 + factor), limit(large));
  const second = Math.min(1 - first, limit(small));
  first = Math.min(1 - second, limit(large));
  return [first, second];
}

// --- 4:3 only ---

// Large plate with two small ones, three, the reverse, three. On phones: one across, then two.
function fixedCycle(count, phone) {
  const blocks = [];
  for (let i = 0; i < count; i += 3) {
    const left = count - i;
    if (phone) {
      blocks.push({ rows: [[i]] });
      if (left > 1) blocks.push({ rows: [left > 2 ? [i + 1, i + 2] : [i + 1]] });
    } else if (left < 3) {
      blocks.push({ rows: [left === 1 ? [i] : [i, i + 1]] });
    } else if (i % 12 === 0) {
      blocks.push({ hero: i, side: "left", rows: [[i + 1], [i + 2]] });
    } else if (i % 12 === 6) {
      blocks.push({ hero: i + 1, side: "right", rows: [[i], [i + 2]] });
    } else {
      blocks.push({ rows: [[i, i + 1, i + 2]] });
    }
  }
  return blocks;
}

// --- Size of one block ---

function measure({ hero, side, rows }, { ratios, columnGap, rowGap, maxHeight, maxSingle }) {
  const sums = rows.map((row) => row.reduce((sum, index) => sum + ratios[index], 0));
  // The height of a stack grows evenly with its width: height = slope * width + offset.
  const slope = sums.reduce((total, sum) => total + 1 / sum, 0);
  const offset = (rows.length - 1) * rowGap
    - columnGap * rows.reduce((total, row, i) => total + (row.length - 1) / sums[i], 0);
  let height;
  let stackWidth = 1;
  if (hero === undefined) {
    // A row that would become too high stays narrower than the page.
    height = Math.min(slope + offset, rows[0].length === 1 ? maxSingle : maxHeight);
    stackWidth = (height - offset) / slope;
  } else {
    height = (1 - columnGap + offset / slope) / (ratios[hero] + 1 / slope);
    stackWidth = (height - offset) / slope;
  }
  const heroWidth = hero === undefined ? 0 : height * ratios[hero];
  const places = [];
  if (hero !== undefined) {
    places.push({ index: hero, x: side === "left" ? 0 : stackWidth + columnGap, y: 0, width: heroWidth, height });
  }
  let y = 0;
  rows.forEach((row, i) => {
    let x = side === "left" ? heroWidth + columnGap : 0;
    const rowHeight = (stackWidth - (row.length - 1) * columnGap) / sums[i];
    for (const index of row) {
      const tileWidth = rowHeight * ratios[index];
      places.push({ index, x, y, width: tileWidth, height: rowHeight });
      x += tileWidth + columnGap;
    }
    y += rowHeight + rowGap;
  });
  return { height, places, blank: hero === undefined ? 1 - stackWidth : 0 };
}

// --- Solver ---

// Finds the cheapest pile of blocks. For each number of photos placed so far it
// keeps the best way for each last block, as that decides what may follow well.
function solve(page) {
  const count = page.ratios.length;
  const best = Array.from({ length: count + 1 }, () => new Map());
  best[0].set("", { cost: 0, kind: "", side: "right", block: null, previous: null });
  for (let start = 0; start < count; start++) {
    for (const block of candidates(start, page)) {
      const own = blockCost(block, page);
      if (own === Infinity) continue;
      const kind = `${block.hero === undefined ? "row" : "hero"}${block.rows.map((row) => row.length)}`;
      const reached = best[start + block.size];
      for (const previous of best[start].values()) {
        const side = block.side || previous.side;
        const cost = previous.cost + own
          + (kind === previous.kind ? 0.5 : 0)                    // the same block twice
          + (block.side && block.side === previous.side ? 0.5 : 0) // large plates change sides
          + (start === 0 && !block.side && block.size > 1 ? 0.1 : 0); // begin with a large plate
        const state = `${kind} ${side}`;
        if (!(reached.get(state)?.cost <= cost)) reached.set(state, { cost, kind, side, block, previous });
      }
    }
  }
  const blocks = [];
  let step = [...best[count].values()].reduce((a, b) => (b.cost < a.cost ? b : a), { cost: Infinity });
  for (; step?.block; step = step.previous) blocks.unshift(step.block);
  return blocks;
}

// All blocks that can begin with a certain photo.
function* candidates(start, { ratios, maxRow, stacks }) {
  const left = ratios.length - start;
  for (let size = 1; size <= Math.min(maxRow, left); size++) {
    yield { size, rows: [Array.from({ length: size }, (_, i) => start + i)] };
  }
  for (const stack of stacks) {
    const size = 1 + stack.reduce((a, b) => a + b);
    if (size > left) continue;
    for (const side of ["left", "right"]) {
      // Where the large plate comes when reading line by line.
      const natural = side === "left" ? 0 : stack[0];
      for (let place = 0; place < size; place++) {
        const others = Array.from({ length: size }, (_, i) => start + i).filter((index) => index !== start + place);
        const rows = stack.map((length) => others.splice(0, length));
        yield { size, side, hero: start + place, rows, disorder: Math.abs(place - natural) };
      }
    }
  }
}

// How far the plates are from the areas they should have; 0 is the look of the fixed cycle.
function blockCost(block, page) {
  const { height, places, blank } = measure(block, page);
  if (height > page.maxHeight + 1e-9 || places.some((place) => !(place.width > 0 && place.height > 0))) return Infinity;
  const alone = places.length === 1;
  let cost = 4 * blank + 0.1 * (block.disorder || 0);
  for (const { index, width, height: tileHeight } of places) {
    const ratio = page.ratios[index];
    const target = alone || index === block.hero
      ? Math.min(page.large * Math.min(1, ratio / STANDARD), 1 / ratio)       // upright: less, or it gets too high
      : Math.min(page.small * Math.max(1, ratio / STANDARD), 0.75 / ratio);  // panorama: more, or it gets too low
    cost += Math.log2(width * tileHeight / target) ** 2;
  }
  return cost;
}
