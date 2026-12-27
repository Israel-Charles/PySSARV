// The view from the car, or of it: the walls of the map raised around it, with the layers in place.
//
// There is no depth buffer. Things are drawn from far to near, so that near ones cover the others.

import { BUMPER, backToFront, carShape, corners } from "./car_shape.js";
import { color, onColorChange, paint, painter } from "./color.js";
import { isFree, touches } from "./walls.js";

const WALL = 0.4, DOTS = 0.15; // heights in meters
const NEAR = 0.05, FAR = 40; // meters ahead of the eye
const FOG = 12; // meters over which things fade
const GRID = 10; // lines on the floor reach this many meters
const REACH = 0.025; // meters between the car and a wall that count as touching
const FADES = 24, LIGHTS = 12;

// How wide each camera sees, in radians: at first, and the limits for zooming.
export const CAMERAS = {
  first: { field: 1.6, narrowest: 0.7, widest: 2.2 },
  hood: { field: 1.5, narrowest: 0.7, widest: 2.2 },
  chase: { field: 1.1, narrowest: 0.25, widest: 1.6 },
};
// Where the chase camera is: turned around the car, and up from the floor. It stays above the walls.
export const BEHIND = { around: 0, above: 0.45 };
export const LOWEST = 0.27, HIGHEST = 1.5;

// `scene` is { grid, walls, layers, car, pose, steering }, with the walls from traceWalls(grid).
export function drawView(c, ratio, camera, { field, around, above }, scene) {
  const { grid, walls, layers, car, pose } = scene;
  const view = { c, ratio, ...stand(camera, car, pose, around, above) };
  const { width, height } = c.canvas;
  view.middle = [width / 2, height * (camera === "chase" ? 0.66 : 0.5)];
  // A tall window would otherwise show mostly floor and sky.
  view.focus = Math.max(width, 0.9 * height) / 2 / Math.tan(field / 2);
  view.horizon = view.middle[1] - view.focus * Math.tan(view.tilt);

  const inside = layers.get("map").shown;
  const showCar = camera !== "first" && (layers.get("car")?.shown ?? true);
  const onMap = (points) => points.map(([x, y]) => fromCar(pose, x, y));
  const edge = onMap(corners(car));
  const touch = touches(grid, edge, onMap(corners(car, REACH)));

  c.setTransform(1, 0, 0, 1, 0, 0);
  c.lineCap = c.lineJoin = "round";
  c.fillStyle = paint("solid");
  c.fillRect(0, 0, width, height);
  c.fillStyle = fading(view, 0, "floor");
  c.fillRect(0, Math.max(view.horizon, 0), width, height);
  floorLines(view);
  const shapes = [...layers].filter(([name, layer]) => layer.shown && name !== "car").flatMap(([, layer]) => layer.shapes);
  for (const shape of shapes) if (shape.kind === "line" || shape.kind === "area") onFloor(view, shape);

  const [cx, cy] = fromCar(pose, car.wheelbase / 2, 0);
  const things = shapes.filter(({ kind }) => kind === "dots").flatMap((shape) => dots(view, shape));
  const hiding = []; // pieces of wall between the eye and the car
  if (inside) {
    const near = Math.hypot(cx - view.x, cy - view.y) + car.length / 2;
    for (const [pieces, name] of [[walls.pieces, "raised"], [touch.pieces, "touching"]]) {
      for (const piece of pieces) {
        const side = (x, y) => (x - piece.ax) * piece.nx + (y - piece.ay) * piece.ny;
        if (side(view.x, view.y) <= 0) continue; // its back
        const away = Math.hypot((piece.ax + piece.bx) / 2 - view.x, (piece.ay + piece.by) / 2 - view.y);
        if (away > FAR) continue;
        const thing = { away: name === "touching" ? away - 0.3 : away, draw: () => wall(view, piece, name, away) };
        (showCar && away < near && side(cx, cy) < 0 ? hiding : things).push(thing);
      }
    }
  }
  drawAll(things);
  if (showCar) {
    onFloor(view, { kind: "area", points: edge.flat(), color: "rgb(0 0 0 / 0.3)" });
    drawCar(view, scene);
  }
  drawAll(hiding);
  if (inside && view.z > WALL) tops(view, walls.loops, touch.tops);
  for (const shape of shapes) if (shape.kind === "mark") marks(view, shape);
  if (!showCar) return;
  if (inside && edge.some((corner) => isHidden(view, grid, corner))) {
    throughWalls(view, scene);
    c.globalAlpha = 0.4;
    for (const piece of touch.pieces) wall(view, piece, "touching", 0);
    c.globalAlpha = 1;
  }
  touchMarks(view, touch.marks);
}

// Where the eye is, and where it looks: `yaw` on the map, and `tilt` down from level.
function stand(camera, car, pose, around, above) {
  let x, y, z, yaw = pose[2], tilt = 0;
  if (camera === "first") {
    [x, y] = fromCar(pose, car.lidar_forward, 0);
    z = 0.25;
  } else if (camera === "hood") {
    [x, y] = fromCar(pose, corners(car)[1][0] / 2, 0);
    [z, tilt] = [0.36, 0.3];
  } else {
    const away = Math.max(1.6, 2.9 * car.length);
    [x, y] = fromCar(pose, car.wheelbase / 2, 0);
    yaw += around;
    tilt = above;
    x -= away * Math.cos(above) * Math.cos(yaw);
    y -= away * Math.cos(above) * Math.sin(yaw);
    z = 0.1 + away * Math.sin(above);
  }
  return { x, y, z, tilt, cos: Math.cos(yaw), sin: Math.sin(yaw), down: Math.sin(tilt), level: Math.cos(tilt) };
}

function fromCar([x, y, heading], ahead, left) {
  const c = Math.cos(heading), s = Math.sin(heading);
  return [x + c * ahead - s * left, y + s * ahead + c * left];
}

// A point as [ahead, left, up] from the eye, along the direction it looks.
function seen({ x, y, z, cos, sin, down, level }, px, py, pz) {
  const dx = px - x, dy = py - y, dz = pz - z, ahead = cos * dx + sin * dy;
  return [level * ahead - down * dz, cos * dy - sin * dx, down * ahead + level * dz];
}

// The points of a line [x, y, x, y, ...] at one height.
function flat(view, points, height) {
  const line = [];
  for (let i = 0; i < points.length; i += 2) line.push(seen(view, points[i], points[i + 1], height));
  return line;
}

// Adds a line to the path, cut off where it passes behind the eye.
function trace({ c, focus, middle: [mx, my] }, line, closed) {
  let pen = false, before = closed ? line.at(-1) : null;
  const go = ([ahead, left, up]) => {
    const x = mx - (focus * left) / ahead, y = my - (focus * up) / ahead;
    if (pen) c.lineTo(x, y);
    else c.moveTo(x, y);
    pen = true;
  };
  for (const now of line) {
    if (before && before[0] < NEAR !== now[0] < NEAR) {
      const share = (NEAR - before[0]) / (now[0] - before[0]);
      go(before.map((value, i) => value + share * (now[i] - value)));
    }
    if (now[0] >= NEAR) go(now);
    else if (!closed) pen = false;
    before = now;
  }
  if (closed && pen) c.closePath();
}

// The color of something level at `height`, which fades with the distance.
function fading({ c, focus, middle, horizon, z, down, level }, height, name) {
  const end = c.canvas.height;
  if (horizon >= end) return paint("solid");
  const fill = c.createLinearGradient(0, horizon, 0, end);
  for (const depth of [FAR, 12, 6, 3, 1.5, 0.75]) {
    const ahead = (depth - down * (z - height)) / level;
    const y = middle[1] - (focus * (down * ahead - level * (z - height))) / depth;
    const place = (y - horizon) / (end - horizon);
    if (place >= 0 && place <= 1) fill.addColorStop(place, shade(name, fade(depth)));
  }
  return fill;
}

// A line every meter, which shows how fast the car moves.
function floorLines(view) {
  const { c, x, y, ratio } = view;
  c.strokeStyle = paint("faint");
  c.lineWidth = ratio;
  c.globalAlpha = 0.35;
  c.beginPath();
  for (let i = -GRID; i <= GRID; i++) {
    const gx = Math.round(x) + i, gy = Math.round(y) + i;
    trace(view, flat(view, [gx, y - GRID, gx, y + GRID], 0));
    trace(view, flat(view, [x - GRID, gy, x + GRID, gy], 0));
  }
  c.stroke();
  c.globalAlpha = 1;
}

function onFloor(view, { kind, points, color: name, size }) {
  const { c, ratio } = view;
  c.fillStyle = c.strokeStyle = paint(name);
  c.beginPath();
  trace(view, flat(view, points, 0), kind === "area");
  if (kind === "area") {
    c.fill();
  } else {
    c.lineWidth = size * ratio;
    c.stroke();
  }
}

function dots(view, { points, color: chosen, size }) {
  const { c, focus, middle: [mx, my], ratio } = view;
  const colorOf = painter(chosen), found = [];
  for (let i = 0; i < points.length; i += 2) {
    const [ahead, left, up] = seen(view, points[i], points[i + 1], DOTS);
    const x = mx - (focus * left) / ahead, y = my - (focus * up) / ahead;
    if (ahead < NEAR || x < 0 || x > c.canvas.width) continue;
    const wide = Math.min(Math.max((focus * 0.012 * size) / ahead, 1.5 * ratio), 5 * ratio);
    found.push({
      away: Math.hypot(points[i] - view.x, points[i + 1] - view.y) - 0.3, // in front of the wall it is on
      draw: () => {
        c.fillStyle = colorOf(i / 2);
        c.fillRect(x - wide / 2, y - wide / 2, wide, wide);
      },
    });
  }
  return found;
}

function marks(view, { points, color: name, size }) {
  const { c, focus, middle: [mx, my], ratio } = view;
  for (let i = 0; i < points.length; i += 2) {
    const [ahead, left, up] = seen(view, points[i], points[i + 1], DOTS);
    if (ahead > NEAR) ring(c, mx - (focus * left) / ahead, my - (focus * up) / ahead, (size / 2) * ratio, ratio, name);
  }
}

// `pixel` is the size of one on the screen, in the units of the canvas.
export function ring(c, x, y, radius, pixel, name) {
  c.beginPath();
  c.arc(x, y, radius, 0, 2 * Math.PI);
  for (const [chosen, width] of [["floor", 6], [name, 3]]) {
    c.strokeStyle = paint(chosen);
    c.lineWidth = width * pixel;
    c.stroke();
  }
}

function drawAll(things) {
  things.sort((a, b) => b.away - a.away);
  for (const { draw } of things) draw();
}

function wall(view, { ax, ay, bx, by, nx, ny }, name, away) {
  const { c, ratio } = view;
  // A little longer than it is, so that no gap shows between two pieces.
  const more = 0.002 + 0.0005 * away, dx = more * ny, dy = -more * nx;
  const low = flat(view, [ax - dx, ay - dy, bx + dx, by + dy], 0), high = flat(view, [bx + dx, by + dy, ax - dx, ay - dy], WALL);
  if (low[0][0] < NEAR && low[1][0] < NEAR && high[0][0] < NEAR && high[1][0] < NEAR) return;
  c.beginPath();
  trace(view, [...low, ...high], true);
  c.fillStyle = shade(name, fade(away), 0.78 + 0.22 * Math.abs(0.6 * nx - 0.8 * ny));
  c.fill();
  if (view.z > WALL) return; // then the tops have an edge
  c.strokeStyle = name === "touching" ? paint(name) : color("--map-edge");
  c.lineWidth = 1.5 * ratio;
  c.beginPath();
  trace(view, high);
  c.stroke();
}

// Fills the path, and a little over its edge so that no gap shows between two faces of the car.
function face({ c, ratio }, fill) {
  c.fillStyle = c.strokeStyle = fill;
  c.lineWidth = 0.7 * ratio;
  c.fill();
  c.stroke();
}

function tops(view, loops, touched) {
  const { c, x, y, ratio } = view;
  const edges = new Path2D();
  for (const loop of loops) trace({ ...view, c: edges }, flat(view, loop, WALL), true);
  const all = new Path2D(edges); // everything around the edges
  trace({ ...view, c: all }, flat(view, [x - FAR, y - FAR, x + FAR, y - FAR, x + FAR, y + FAR, x - FAR, y + FAR], WALL), true);
  c.fillStyle = fading(view, WALL, "top");
  c.fill(all, "evenodd");
  c.strokeStyle = color("--map-edge");
  c.lineWidth = 1.5 * ratio;
  c.stroke(edges);
  c.beginPath();
  for (const cell of touched) trace(view, flat(view, cell, WALL), true);
  face(view, paint("touching"));
}

function drawCar(view, { car, pose, steering }) {
  const { c } = view, [x, y, heading] = pose;
  const cos = Math.cos(heading), sin = Math.sin(heading);
  const eye = [cos * (view.x - x) + sin * (view.y - y), cos * (view.y - y) - sin * (view.x - x), view.z];
  for (const { color: name, faces } of backToFront(carShape(car, steering), eye)) {
    for (const { points, normal } of faces) {
      if (points[0].reduce((sum, value, i) => sum + (eye[i] - value) * normal[i], 0) <= 0) continue;
      c.beginPath();
      trace(view, points.map(([ahead, left, up]) => seen(view, ...fromCar(pose, ahead, left), up)), true);
      face(view, shade(name, 0, 0.8 + 0.2 * normal[2] - 0.12 * Math.abs(normal[1])));
    }
  }
}

// Draws the car again, half transparent, for the parts that a wall hides.
const layer = new OffscreenCanvas(1, 1);

function throughWalls(view, scene) {
  const { width, height } = view.c.canvas;
  Object.assign(layer, { width, height }); // clears it too
  const c = layer.getContext("2d");
  c.lineJoin = "round";
  drawCar({ ...view, c }, scene);
  view.c.globalAlpha = 0.6;
  view.c.drawImage(layer, 0, 0);
}

// Whether a wall is between the eye and a corner of the car on the floor.
function isHidden({ x, y, z }, grid, [px, py]) {
  const share = Math.min(WALL / z, 1), dx = share * (x - px), dy = share * (y - py);
  const count = Math.ceil((2 * Math.hypot(dx, dy)) / grid.resolution);
  for (let i = 1; i < count; i++) {
    if (!isFree(grid, px + (i / count) * dx, py + (i / count) * dy)) return true;
  }
  return false;
}

function touchMarks(view, marks) {
  const { c, ratio } = view;
  c.beginPath();
  for (const mark of marks) trace(view, flat(view, mark, BUMPER));
  for (const [name, width] of [["car-detail", 7], ["touching", 4]]) {
    c.strokeStyle = paint(name);
    c.lineWidth = width * ratio;
    c.stroke();
  }
}

// From 0 up close to 1 far away.
function fade(depth) {
  return 1 - Math.exp(-depth / FOG);
}

const shades = new Map();
onColorChange(() => shades.clear());

// A color from the palette, faded by `far`, with some of the light.
function shade(name, far, light = 1) {
  const step = Math.round(far * FADES), bright = Math.round(light * 4 * LIGHTS);
  const key = `${name} ${step} ${bright}`;
  if (!shades.has(key)) {
    const [a, b] = [name, "solid"].map((one) => paint(one).match(/[\d.]+/g).map(Number));
    const mixed = a.slice(0, 3).map((value, i) => Math.round((value * (1 - step / FADES) * bright) / 4 / LIGHTS + (b[i] * step) / FADES));
    shades.set(key, `rgb(${mixed.join(" ")})`);
  }
  return shades.get(key);
}
