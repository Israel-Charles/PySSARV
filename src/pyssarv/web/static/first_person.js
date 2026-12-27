// What the car sees: the walls of the map raised around it, with the layers drawn in place.

import { color, paint } from "./color.js";

const EYE = 0.25, WALL = 0.4, DOTS = 0.15; // heights in meters
const NEAR = 0.05, FAR = 40; // meters ahead of the eye
const FOG = 12; // meters over which things fade
const COLUMN = 2; // pixels
const GRID = 10; // lines on the floor reach this many meters
const FADES = 24, LIGHTS = 12;

// `eye` is [x, y, heading], `field` the horizontal field of view in radians, and `grid` the map:
// { free, width, height, resolution, origin }, with the top row first in `free`.
export function drawFirstPerson(c, ratio, eye, field, grid, layers) {
  const { width, height } = c.canvas;
  const view = {
    c, ratio, width, height,
    focus: width / 2 / Math.tan(field / 2),
    horizon: height / 2,
    x: eye[0], y: eye[1], cos: Math.cos(eye[2]), sin: Math.sin(eye[2]),
  };
  const inside = layers.get("map").shown;
  view.cell = (view.focus * grid.resolution) / COLUMN; // columns that a map cell covers from 1 m away
  const near = inside ? smooth(cast(view, grid), view.cell) : null;
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.lineCap = c.lineJoin = "round";
  background(view);
  floorLines(view);
  const shapes = [...layers].filter(([name, layer]) => layer.shown && name !== "car").flatMap(([, layer]) => layer.shapes);
  // Walls are taller than the eye, so they cover everything on the floor behind them.
  for (const shape of shapes) if (shape.kind !== "dots") onFloor(view, shape);
  if (near) walls(view, near);
  for (const shape of shapes) if (shape.kind === "dots") dots(view, shape, near);
}

// One over the distance ahead at which each column meets a wall.
function cast({ width, focus, x, y, cos, sin }, { free, width: columns, height: rows, resolution, origin }) {
  const [ox, oy, turn] = origin, tc = Math.cos(turn), ts = Math.sin(turn);
  const px = (tc * (x - ox) + ts * (y - oy)) / resolution, py = (tc * (y - oy) - ts * (x - ox)) / resolution;
  const near = new Float32Array(Math.ceil(width / COLUMN));
  for (let i = 0; i < near.length; i++) {
    const left = (width / 2 - (i + 0.5) * COLUMN) / focus;
    const mx = cos - sin * left, my = sin + cos * left; // moves 1 m ahead
    const dx = (tc * mx + ts * my) / resolution, dy = (tc * my - ts * mx) / resolution;
    let column = Math.floor(px), row = Math.floor(py), depth = 0;
    const stepX = Math.sign(dx), stepY = Math.sign(dy);
    const acrossX = Math.abs(1 / dx), acrossY = Math.abs(1 / dy);
    let nextX = dx ? (column + (dx > 0) - px) / dx : Infinity, nextY = dy ? (row + (dy > 0) - py) / dy : Infinity;
    while (depth < FAR) {
      if (nextX < nextY) {
        depth = nextX;
        nextX += acrossX;
        column += stepX;
      } else {
        depth = nextY;
        nextY += acrossY;
        row += stepY;
      }
      if (column < 0 || row < 0 || column >= columns || row >= rows || !free[(rows - 1 - row) * columns + column]) break;
    }
    near[i] = 1 / Math.min(Math.max(depth, NEAR), FAR);
  }
  return near;
}

// Takes out the steps between map cells. A flat wall is a straight line in one over the distance,
// so averaging that keeps it flat. Edges where the distance jumps are left alone.
function smooth(near, cell) {
  const even = new Float32Array(near.length);
  for (let i = 0; i < near.length; i++) {
    let sum = near[i], count = 1;
    const reach = across(cell, near[i]);
    for (let side = 1; side <= reach; side++) {
      const a = near[i - side], b = near[i + side];
      if (a === undefined || b === undefined || jumps(a, near[i]) || jumps(b, near[i])) break;
      sum += a + b;
      count += 2;
    }
    even[i] = sum / count;
  }
  return even;
}

// Columns to look to each side, a little more than a map cell covers there.
function across(cell, near) {
  return Math.min(Math.max(Math.ceil(1.3 * cell * near), 3), 160);
}

// Whether two columns next to each other show different walls.
function jumps(a, b) {
  const apart = Math.abs(1 / a - 1 / b);
  return apart > 0.15 && apart > 0.15 / Math.max(a, b);
}

function background({ c, width, height, horizon, focus }) {
  c.fillStyle = color("--map-solid");
  c.fillRect(0, 0, width, horizon);
  const floor = c.createLinearGradient(0, horizon, 0, height);
  for (const depth of [FAR, 12, 6, 3, 1.5, 0.75]) {
    const place = (focus * EYE) / depth / (height - horizon);
    if (place <= 1) floor.addColorStop(place, mix("--map-floor", "--map-solid", fade(depth)));
  }
  c.fillStyle = floor;
  c.fillRect(0, horizon, width, height - horizon);
}

// A line every meter, which shows how fast the car moves.
function floorLines(view) {
  const { c, x, y, ratio } = view;
  c.strokeStyle = color("--map-faint");
  c.lineWidth = ratio;
  c.globalAlpha = 0.35;
  c.beginPath();
  for (let i = -GRID; i <= GRID; i++) {
    const gx = Math.round(x) + i, gy = Math.round(y) + i;
    trace(view, [gx, y - GRID, gx, y + GRID]);
    trace(view, [x - GRID, gy, x + GRID, gy]);
  }
  c.stroke();
  c.globalAlpha = 1;
}

function onFloor(view, { kind, points, color: name, size }) {
  const { c, ratio } = view;
  c.fillStyle = c.strokeStyle = paint(name);
  c.beginPath();
  if (kind === "area") {
    trace(view, [...points, points[0], points[1]], true);
    c.fill();
  } else {
    trace(view, points);
    c.lineWidth = size * ratio;
    c.stroke();
  }
}

// Adds a line on the floor to the path, cut off where it passes behind the eye.
function trace({ c, width, horizon, focus, x, y, cos, sin }, points, joined = false) {
  let before = null, pen = false;
  const go = (ahead, left) => {
    const at = [width / 2 - (focus * left) / ahead, horizon + (focus * EYE) / ahead];
    if (pen) c.lineTo(...at);
    else c.moveTo(...at);
    pen = true;
  };
  for (let i = 0; i < points.length; i += 2) {
    const dx = points[i] - x, dy = points[i + 1] - y;
    const now = [cos * dx + sin * dy, cos * dy - sin * dx];
    if (before && before[0] < NEAR !== now[0] < NEAR) {
      const share = (NEAR - before[0]) / (now[0] - before[0]);
      go(NEAR, before[1] + share * (now[1] - before[1]));
    }
    if (now[0] >= NEAR) go(...now);
    else if (!joined) pen = false;
    before = now;
  }
}

function walls({ c, width, horizon, focus, ratio, cos, sin, cell }, near) {
  const shades = wallShades();
  let light = LIGHTS - 1;
  const top = (i) => horizon - focus * (WALL - EYE) * near[i];
  for (let i = 0; i < near.length; i++) {
    // The wall's direction, from its place a few columns to each side.
    const reach = across(cell, near[i]);
    const a = Math.max(0, i - reach), b = Math.min(near.length - 1, i + reach);
    if (!jumps(near[a], near[b])) {
      const left = (j) => (width / 2 - (j + 0.5) * COLUMN) / focus / near[j];
      const ahead = 1 / near[b] - 1 / near[a], aside = left(b) - left(a);
      const mx = cos * ahead - sin * aside, my = sin * ahead + cos * aside;
      light = Math.round((LIGHTS - 1) * Math.abs(0.8 * mx + 0.6 * my) / (Math.hypot(mx, my) || 1));
    }
    c.fillStyle = shades[Math.round(fade(1 / near[i]) * (FADES - 1))][light];
    const y = top(i);
    c.fillRect(i * COLUMN, y, COLUMN, horizon + focus * EYE * near[i] - y);
  }
  c.strokeStyle = color("--map-edge");
  c.lineWidth = 1.5 * ratio;
  c.beginPath();
  for (let i = 0; i < near.length; i++) {
    if (i && !jumps(near[i], near[i - 1])) c.lineTo((i + 0.5) * COLUMN, top(i));
    else c.moveTo((i + 0.5) * COLUMN, top(i));
  }
  c.stroke();
}

function dots({ c, width, horizon, focus, ratio, x, y, cos, sin }, { points, color: name, size }, near) {
  c.fillStyle = paint(name);
  for (let i = 0; i < points.length; i += 2) {
    const dx = points[i] - x, dy = points[i + 1] - y;
    const ahead = cos * dx + sin * dy;
    if (ahead < NEAR) continue;
    const across = width / 2 - (focus * (cos * dy - sin * dx)) / ahead;
    if (across < 0 || across >= width) continue;
    if (near && ahead > 1 / near[Math.floor(across / COLUMN)] + 0.3) continue; // behind a wall
    const wide = Math.min(Math.max((focus * 0.012 * size) / ahead, 1.5 * ratio), 5 * ratio);
    c.fillRect(across - wide / 2, horizon + (focus * (EYE - DOTS)) / ahead - wide / 2, wide, wide);
  }
}

function fade(depth) {
  return 1 - Math.exp(-depth / FOG);
}

let shades = null, madeFrom = "";

// The color of a wall by distance, then by how much light its direction catches.
function wallShades() {
  const from = color("--map-raised") + color("--map-solid");
  if (from !== madeFrom) {
    madeFrom = from;
    shades = Array.from({ length: FADES }, (_, far) => Array.from({ length: LIGHTS }, (_, light) =>
      mix("--map-raised", "--map-solid", far / (FADES - 1), 0.78 + (0.22 * light) / (LIGHTS - 1))));
  }
  return shades;
}

function mix(from, to, share, light = 1) {
  const [a, b] = [from, to].map((name) => color(name).match(/[\d.]+/g).map(Number));
  return `rgb(${a.slice(0, 3).map((value, i) => Math.round(light * value * (1 - share) + b[i] * share)).join(" ")})`;
}
