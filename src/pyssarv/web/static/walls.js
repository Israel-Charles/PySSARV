// The walls of a map as lines instead of pixels, and where a car touches them.
//
// A `grid` is { free, width, height, resolution, origin }, with the top row first in `free`.

const AROUND = 3; // sides of map cells to average, each way
const LOOSE = 0.4; // map cells that a line may be away from that average
const SMALL = 16; // loops with fewer sides than this keep their exact shape
const LONGEST = 0.5; // meters in one piece of wall
const MOVES = [[1, 0], [0, 1], [-1, 0], [0, -1]];

// Returns { loops, pieces }. Loops are [x, y, x, y, ...] around each part of the floor and each
// obstacle. Pieces are the same lines cut short, so that they can be sorted by distance.
export function traceWalls(grid) {
  const loops = edges(grid).map((corners) => toMap(grid, corners.length < SMALL ? corners : straighten(smooth(corners))));
  return { loops, pieces: loops.flatMap((loop) => cut(loop)) };
}

export function isFree(grid, x, y) {
  return freeCell(grid, ...toCell(grid, x, y));
}

// Where the edge of the car is at a wall. `edge` holds the corners of the car on the map, and `reach`
// the same corners a little further out. Returns { marks, pieces, tops }: lines along the car, and the
// sides and tops of the map cells it touches.
export function touches(grid, edge, reach) {
  const along = [], hit = [], cells = new Map();
  for (let i = 0; i < edge.length; i++) {
    const [a, b, far, next] = [edge[i], edge[(i + 1) % edge.length], reach[i], reach[(i + 1) % edge.length]];
    const count = Math.ceil((2.5 * Math.hypot(b[0] - a[0], b[1] - a[1])) / grid.resolution);
    for (let step = 0; step < count; step++) {
      const between = (from, to) => from.map((value, axis) => value + (step / count) * (to[axis] - value));
      const cell = toCell(grid, ...between(far, next));
      along.push(between(a, b));
      hit.push(!freeCell(grid, ...cell));
      if (hit.at(-1)) cells.set(cell.join(), cell);
    }
  }
  const middle = (i, j) => along.at(i).map((value, axis) => (value + along[j % along.length][axis]) / 2);
  const marks = along.flatMap((point, i) => (hit[i] ? [[...middle(i - 1, i), ...point, ...middle(i, i + 1)]] : []));
  const pieces = [], tops = [];
  for (const [column, row] of cells.values()) {
    const corners = [[column, row], [column + 1, row], [column + 1, row + 1], [column, row + 1]];
    tops.push(toMap(grid, corners));
    for (const [side, [dx, dy]] of [[0, -1], [1, 0], [0, 1], [-1, 0]].entries()) {
      if (freeCell(grid, column + dx, row + dy)) {
        pieces.push(...cut(toMap(grid, [corners[(side + 1) % 4], corners[side]]), false));
      }
    }
  }
  return { marks, pieces, tops };
}

function freeCell({ free, width, height }, column, row) {
  return column >= 0 && row >= 0 && column < width && row < height && free[(height - 1 - row) * width + column] === 1;
}

// Column and row, counted from the bottom left.
function toCell({ resolution, origin: [ox, oy, turn] }, x, y) {
  const c = Math.cos(turn), s = Math.sin(turn), dx = x - ox, dy = y - oy;
  return [Math.floor((c * dx + s * dy) / resolution), Math.floor((c * dy - s * dx) / resolution)];
}

function toMap({ resolution, origin: [ox, oy, turn] }, points) {
  const c = resolution * Math.cos(turn), s = resolution * Math.sin(turn);
  return points.flatMap(([x, y]) => [ox + c * x - s * y, oy + s * x + c * y]);
}

// Loops of cell corners between the floor and everything else, with the floor on the left.
function edges(grid) {
  const { width, height } = grid, wide = width + 1;
  const ways = new Uint8Array(wide * (height + 1)); // a bit for each of the MOVES that follows an edge
  for (let row = 0; row < height; row++) {
    for (let column = 0; column < width; column++) {
      if (!freeCell(grid, column, row)) continue;
      const at = row * wide + column;
      if (!freeCell(grid, column, row - 1)) ways[at] |= 1;
      if (!freeCell(grid, column + 1, row)) ways[at + 1] |= 2;
      if (!freeCell(grid, column, row + 1)) ways[at + wide + 1] |= 4;
      if (!freeCell(grid, column - 1, row)) ways[at + wide] |= 8;
    }
  }
  const loops = [];
  for (let start = 0; start < ways.length; start++) {
    while (ways[start]) {
      const loop = [];
      let at = start, way = Math.log2(ways[at] & -ways[at]);
      do {
        ways[at] &= ~(1 << way);
        loop.push([at % wide, Math.floor(at / wide)]);
        at += MOVES[way][0] + wide * MOVES[way][1];
        // Left first: floor cells that only share a corner are not connected.
        way = [way + 1, way, way + 3].map((next) => next % 4).find((next) => ways[at] & (1 << next));
      } while (way !== undefined);
      loops.push(loop);
    }
  }
  return loops;
}

// Averages the corners along the loop, which takes out the steps between cells.
function smooth(corners) {
  const count = corners.length;
  return corners.map((_, i) => {
    let x = 0, y = 0;
    for (let side = -AROUND; side < AROUND; side++) {
      const [cx, cy] = corners[(i + side + count) % count];
      x += cx;
      y += cy;
    }
    return [x / 2 / AROUND, y / 2 / AROUND];
  });
}

// Leaves out the points that a straight line passes anyway (Douglas-Peucker).
function straighten(points) {
  const away = points.map(([x, y]) => Math.hypot(x - points[0][0], y - points[0][1]));
  const half = away.reduce((best, value, i) => (value > away[best] ? i : best), 0);
  const closed = [...points, points[0]];
  const keep = new Set([0, half]);
  const spans = [[0, half], [half, points.length]];
  while (spans.length) {
    const [from, to] = spans.pop();
    const [ax, ay] = closed[from], dx = closed[to][0] - ax, dy = closed[to][1] - ay;
    const length = Math.hypot(dx, dy) || 1;
    let worst = LOOSE, at = 0;
    for (let i = from + 1; i < to; i++) {
      const off = Math.abs(dx * (closed[i][1] - ay) - dy * (closed[i][0] - ax)) / length;
      if (off > worst) [worst, at] = [off, i];
    }
    if (at) {
      keep.add(at);
      spans.push([from, at], [at, to]);
    }
  }
  return [...keep].sort((a, b) => a - b).map((i) => points[i]);
}

// Short pieces { ax, ay, bx, by, nx, ny } of a line, where n points to its left.
function cut(points, closed = true) {
  const pieces = [];
  for (let i = 0; i < points.length - (closed ? 0 : 2); i += 2) {
    const x = points[i], y = points[i + 1];
    const dx = points[(i + 2) % points.length] - x, dy = points[(i + 3) % points.length] - y;
    const length = Math.hypot(dx, dy), count = Math.ceil(length / LONGEST);
    for (let part = 0; part < count; part++) {
      const a = part / count, b = (part + 1) / count;
      pieces.push({ ax: x + a * dx, ay: y + a * dy, bx: x + b * dx, by: y + b * dy, nx: -dy / length, ny: dx / length });
    }
  }
  return pieces;
}
