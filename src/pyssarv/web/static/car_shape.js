// The car as simple solids, built from its measurements. Positions are [forward, left, up] in meters
// from the middle of the rear axle, on the floor.

export const BUMPER = 0.08; // height of the bumpers' top edge, in meters

// The corners of the area that the car takes up, `extra` meters larger on every side.
export function corners({ length, width, wheelbase }, extra = 0) {
  const overhang = (length - wheelbase) / 2 + extra, side = width / 2 + extra;
  const front = wheelbase + overhang;
  return [[front, side], [-overhang, side], [-overhang, -side], [front, -side]];
}

// Solids as { color, faces: [{ points, normal }], low, high }, where low and high are their limits.
export function carShape({ length, width, wheelbase, lidar_forward: lidar, max_steering: most }, steering) {
  const [[front, side], [rear]] = corners({ length, width, wheelbase });
  const radius = 0.16 * wheelbase, tire = 0.13 * width;
  // Turned front wheels stay within the car's width.
  const turned = radius * Math.sin(most) + (tire / 2) * Math.cos(most), gap = radius + 0.012;
  const inner = Math.max(side - 2 * turned - 0.005, 0.2 * side), back = wheelbase / 2;
  const solids = [
    box("car", [rear + 0.03, -inner, 0.03], [front - 0.03, inner, 0.07]),
    box("car", [rear, -side, 0.025], [Math.min(rear + 0.03, -gap), side, BUMPER]),
    box("car", [Math.max(front - 0.03, wheelbase + gap), -side, 0.025], [front, side, BUMPER]),
    box("car", [gap, inner, 0.03], [wheelbase - gap, side, 0.065]),
    box("car", [gap, -side, 0.03], [wheelbase - gap, -inner, 0.065]),
  ];
  for (const left of [1, -1]) {
    solids.push(wheel(radius, tire, 0, left * (side - tire / 2), 0));
    solids.push(wheel(radius, tire, wheelbase, left * (side - turned), steering));
  }
  // The electronics under a cover, next to the LiDAR.
  const mast = 0.034, clear = mast + 0.015;
  const [from, to] = lidar > back ? [rear + 0.05, Math.min(wheelbase, lidar - clear)] : [Math.max(0, lidar + clear), front - 0.05];
  if (to > from) {
    const wide = 0.8 * inner, slope = Math.min(0.03, (to - from) / 4);
    solids.push(between("car", ring4(from, -wide, to, wide, 0.07), ring4(from + slope, 0.012 - wide, to - slope, wide - 0.012, 0.125)));
  }
  solids.push(between("lidar", round(mast, lidar, 0.07), round(mast, lidar, 0.16)));
  return solids;
}

function box(color, [x1, y1, z1], [x2, y2, z2]) {
  return between(color, ring4(x1, y1, x2, y2, z1), ring4(x1, y1, x2, y2, z2));
}

function ring4(x1, y1, x2, y2, z) {
  return [[x1, y1, z], [x2, y1, z], [x2, y2, z], [x1, y2, z]];
}

function round(radius, x, z) {
  return circle(12, (c, s) => [x + radius * c, radius * s, z]);
}

function wheel(radius, wide, x, y, angle) {
  const cos = Math.cos(angle), sin = Math.sin(angle);
  const rim = (side) => circle(14, (c, s) => [x + radius * c * cos - side * sin, y + radius * c * sin + side * cos, radius + radius * s]);
  return between("tire", rim(-wide / 2), rim(wide / 2));
}

function circle(count, point) {
  return Array.from({ length: count }, (_, i) => point(Math.cos((2 * Math.PI * i) / count), Math.sin((2 * Math.PI * i) / count)));
}

// The solid between two outlines with the same number of corners.
function between(color, one, two) {
  const all = [...one, ...two];
  const middle = [0, 1, 2].map((axis) => all.reduce((sum, point) => sum + point[axis], 0) / all.length);
  const sides = one.map((point, i) => {
    const next = (i + 1) % one.length;
    return [point, one[next], two[next], two[i]];
  });
  const faces = [one, two, ...sides].map((points) => ({ points, normal: outward(points, middle) }));
  const limit = (pick) => [0, 1, 2].map((axis) => pick(...all.map((point) => point[axis])));
  return { color, faces, low: limit(Math.min), high: limit(Math.max) };
}

// The direction that a flat face looks to, away from the `middle` of its solid.
function outward([a, b, c], middle) {
  const [ux, uy, uz] = b.map((value, i) => value - a[i]), [vx, vy, vz] = c.map((value, i) => value - a[i]);
  const normal = [uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx];
  const side = normal.reduce((sum, value, i) => sum + value * (a[i] - middle[i]), 0);
  const size = Math.hypot(...normal) * (side < 0 ? -1 : 1) || 1;
  return normal.map((value) => value / size);
}

// Sorts the solids so that each one comes after those it may hide from the `eye`.
export function backToFront(solids, eye) {
  const left = [...solids], sorted = [];
  while (left.length) {
    const next = left.findIndex((one) => left.every((other) => other === one || !mayHide(one, other, eye)));
    sorted.push(...left.splice(Math.max(next, 0), 1));
  }
  return sorted;
}

// Not when the eye and `other` are on the same side of a gap between the two.
function mayHide(one, other, eye) {
  const same = 1e-6;
  return ![0, 1, 2].some((axis) =>
    (other.high[axis] <= one.low[axis] + same && eye[axis] <= one.low[axis] + same) ||
    (other.low[axis] >= one.high[axis] - same && eye[axis] >= one.high[axis] - same));
}
