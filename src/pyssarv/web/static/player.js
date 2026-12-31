// Plays a recording: what was where at any moment. Times are in seconds from the start of the run.

const KEPT_PARTS = 12;
const LONGEST_STEP = 0.1; // between two states that are joined by a line
const FARTHEST_STEP = 1; // meters. Further than that, the car was carried
const AHEAD_S = 1, AHEAD_STEP_S = 0.02; // of the way that commands would lead

export class Player {
  run = null; // what `open` got
  time = 0;
  speed = 1;
  playing = false;
  #parts = new Map(); // number: what the server sent
  #fetching = false;
  #last = 0; // when the last frame was shown
  #shapes = new WeakMap(); // drawings that are ready for the map
  #generation = 0;
  #then = []; // the way of the run that this one tried again

  // `fetch(number)` promises a part. `show(moment)` is called with each moment, and `changed()` when
  // it begins or stops to play.
  constructor({ fetch, show, changed }) {
    this.fetch = fetch;
    this.show = show;
    this.changed = changed;
  }

  open(run, at = 0) {
    this.#generation++;
    this.#parts.clear();
    this.run = run;
    this.#then = linesOf(run.before?.state).map((points) => ({ kind: "line", color: "then", size: 1.5, points }));
    this.pause();
    this.seek(at);
  }

  get length() {
    return this.run?.seconds ?? 0;
  }

  play() {
    if (!this.run || this.playing) return;
    if (this.time >= this.length - 1e-3) this.time = 0;
    this.playing = true;
    this.#last = performance.now();
    requestAnimationFrame((now) => this.#tick(now));
    this.changed();
  }

  pause() {
    if (!this.playing) return;
    this.playing = false;
    this.changed();
  }

  seek(time) {
    if (!this.run) return;
    this.time = Math.min(Math.max(time, 0), this.length);
    this.#present();
  }

  // To the next state that was recorded, or back to the one before.
  step(way) {
    this.pause();
    const times = this.run?.state?.time;
    if (!times?.length) return this.seek(this.time + way / 100);
    const at = before(times, this.time + 1e-4);
    this.seek(times[Math.min(Math.max(at + way, 0), times.length - 1)]);
  }

  #tick(now) {
    if (!this.playing) return;
    const passed = Math.min((now - this.#last) / 1000, 0.25); // a tab in the background sleeps
    this.#last = now;
    this.time += passed * this.speed;
    if (this.time >= this.length) {
      this.time = this.length;
      this.pause();
    }
    this.#present();
    requestAnimationFrame((next) => this.#tick(next));
  }

  #present() {
    const { run, time } = this;
    this.#load();
    const car = latest(run.cars, time) ?? run.cars[0] ?? null;
    const state = stateAt(run.state, time);
    const layers = { ...this.#drawings(time, state) };
    const then = this.#before(time, state, car, layers);
    if (state && car) layers.car = drawCar(state, car);
    if (run.scans) layers.lidar = this.#lidar(time, car);
    this.show({
      time, car, state, layers, then,
      track: latest(run.tracks, time) ?? run.tracks[0] ?? null,
      control: latest(run.control, time) ?? run.control[0] ?? null,
      asked: row(run.asked, time),
      telemetry: row(run.telemetry, time),
      driver: latest(run.drivers, time)?.entry ?? "",
      doing: Object.fromEntries(Object.entries(run.assists).map(([name, list]) => [name, latest(list, time)?.doing ?? ""])),
      loaded: this.#part(time) !== undefined,
    });
  }

  // What happened at this time in the run that this one tried again. Adds it to the map.
  #before(time, state, car, layers) {
    const { run } = this, { before } = run;
    if (!before?.state) return null;
    const then = { state: stateAt(before.state, time), asked: row(before.asked, time) };
    layers.what_happened = then.state && car ? [...this.#then, outline(then.state, car)] : this.#then;
    if (run.decides_only && state && car) {
      const fastest = latest(run.fastest, time)?.speed ?? Infinity;
      layers.next_second = [[before.asked, "then", 2], [run.asked, "now", 3]].filter(([asked]) => asked?.time.length)
        .map(([asked, color, size]) => ({ kind: "line", color, size, points: wayAhead(asked, time, state, car, fastest) }));
    }
    return then;
  }

  #part(time) {
    return this.#parts.get(Math.floor(time / this.run.part_s));
  }

  #drawings(time, state) {
    const part = this.#part(time), layers = {};
    for (const name of this.run.layers) {
      const drawing = latest(part?.layers[name], time) ?? latest(this.run.few[name], time);
      layers[name] = drawing ? this.#ready(drawing, state?.pose) : [];
    }
    return layers;
  }

  // The shapes of a drawing in meters on the map.
  #ready(drawing, pose) {
    let shapes = this.#shapes.get(drawing);
    if (!shapes) {
      shapes = drawing.shapes.map((shape) => ({ ...shape, points: meters(shape.points) }));
      this.#shapes.set(drawing, shapes);
    }
    if (!drawing.from_car || !pose) return shapes;
    return shapes.map((shape) => ({ ...shape, points: onMap(shape.points, pose) }));
  }

  // The hits of the latest scan, seen from where the car was then.
  #lidar(time, car) {
    const scan = latest(this.#part(time)?.scans, time);
    if (!scan) return [];
    let shapes = this.#shapes.get(scan);
    if (!shapes) {
      const { first, step, farthest } = scan, ranges = meters(scan.ranges);
      const points = [], values = [];
      for (let i = 0; i < ranges.length; i++) {
        if (ranges[i] >= farthest - 5e-4) continue;
        const angle = first + i * step;
        points.push((car?.lidar_forward ?? 0) + ranges[i] * Math.cos(angle), ranges[i] * Math.sin(angle));
        values.push(ranges[i]);
      }
      const color = this.run.colors ? { ...this.run.colors, values } : "start";
      const pose = scan.pose ?? stateAt(this.run.state, scan.time)?.pose ?? [0, 0, 0];
      shapes = [{ kind: "dots", color, size: 4, points: onMap(points, pose) }];
      this.#shapes.set(scan, shapes);
    }
    return shapes;
  }

  // Get the part that is shown, then those that follow. One at a time, so that a jump is quick.
  async #load() {
    if (this.#fetching) return;
    this.#fetching = true;
    const generation = this.#generation;
    try {
      for (let wanted = this.#missing(); wanted !== null; wanted = this.#missing()) {
        const part = await this.fetch(wanted);
        if (generation !== this.#generation) break;
        this.#parts.set(wanted, part);
        const now = this.time / this.run.part_s;
        while (this.#parts.size > KEPT_PARTS) {
          const far = [...this.#parts.keys()].reduce((a, b) => (Math.abs(a - now) > Math.abs(b - now) ? a : b));
          this.#parts.delete(far);
        }
        if (wanted === Math.floor(now) && !this.playing) this.#present();
      }
    } catch {
      // The connection was lost, or the file is gone. Whoever answers for `fetch` has said so.
      this.pause();
    } finally {
      this.#fetching = false;
    }
    if (generation !== this.#generation && this.run) this.#load();
  }

  #missing() {
    const { part_s: length } = this.run, now = Math.floor(this.time / length);
    const last = Math.floor(this.length / length), ahead = 1 + Math.ceil(this.speed / 2);
    for (let number = now; number <= Math.min(last, now + ahead); number++) {
      if (!this.#parts.has(number)) return number;
    }
    return null;
  }
}

// Where in rising `times` the last one is that is not after `time`, or -1.
export function before(times, time) {
  let low = 0, high = times.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (times[middle] <= time) low = middle + 1;
    else high = middle;
  }
  return low - 1;
}

// The last of some things with a `time` that is not after this one.
function latest(list, time) {
  if (!list?.length) return null;
  let low = 0, high = list.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (list[middle].time <= time + 1e-6) low = middle + 1;
    else high = middle;
  }
  return list[low - 1] ?? null;
}

// The values of some columns at a time.
function row(columns, time) {
  if (!columns) return null;
  if (!columns.time.length) return null;
  const at = Math.max(before(columns.time, time + 1e-4), 0);
  return Object.fromEntries(Object.entries(columns).map(([name, column]) => [name, column[at]]));
}

// The state of the car, with its place between two states that were recorded.
function stateAt(states, time) {
  const now = row(states, time);
  if (!now) return null;
  now.pose = [now.x, now.y, now.heading];
  const at = before(states.time, time + 1e-4), next = at + 1;
  const span = states.time[next] - now.time;
  if (time > now.time && span > 0 && span <= LONGEST_STEP) {
    const share = Math.min((time - now.time) / span, 1);
    const [dx, dy] = [states.x[next] - now.x, states.y[next] - now.y];
    if (Math.hypot(dx, dy) < FARTHEST_STEP) {
      const turn = states.heading[next] - now.heading;
      now.pose = [now.x + share * dx, now.y + share * dy, now.heading + share * (turn - 2 * Math.PI * Math.round(turn / (2 * Math.PI)))];
    }
  }
  return now;
}

// The way of the car as lines, with a gap wherever it was carried.
export function linesOf(state) {
  if (!state?.x.length) return [];
  const { x, y } = state, every = Math.max(1, Math.floor(x.length / 6000)), lines = [];
  let line = [];
  for (let i = 0; i < x.length; i += every) {
    if (line.length && Math.hypot(x[i] - line.at(-2), y[i] - line.at(-1)) > FARTHEST_STEP) {
      lines.push(line);
      line = [];
    }
    line.push(x[i], y[i]);
  }
  return [...lines, line];
}

// Where the car would get to in the next second with these commands, if its tires do not slide.
function wayAhead(asked, time, state, car, fastest) {
  let [x, y, heading] = state.pose, { speed, steering } = state;
  const points = [x, y], step = AHEAD_STEP_S;
  for (let passed = 0; passed < AHEAD_S; passed += step) {
    const wanted = row(asked, time + passed), top = Math.min(fastest, car.max_speed);
    const slower = Math.abs(wanted.speed) < Math.abs(speed) || wanted.speed * speed < 0;
    speed = toward(speed, within(wanted.speed, top), step * (slower ? car.max_braking : car.max_acceleration));
    steering = toward(steering, within(wanted.steering, car.max_steering), step * car.steering_speed);
    heading += (step * speed * Math.tan(steering)) / car.wheelbase;
    x += step * speed * Math.cos(heading);
    y += step * speed * Math.sin(heading);
    points.push(x, y);
  }
  return points;
}

const within = (value, limit) => Math.min(Math.max(value, -limit), limit);
const toward = (value, wanted, most) => value + within(wanted - value, most);

// Millimeters take less space on their way here.
function meters(numbers) {
  return numbers instanceof Int16Array || numbers instanceof Uint16Array ? Float32Array.from(numbers, (one) => one / 1000) : numbers;
}

function onMap(points, [x, y, heading]) {
  const c = Math.cos(heading), s = Math.sin(heading), moved = new Float32Array(points.length);
  for (let i = 0; i < points.length; i += 2) {
    moved[i] = x + c * points[i] - s * points[i + 1];
    moved[i + 1] = y + s * points[i] + c * points[i + 1];
  }
  return moved;
}

// Only the edge of a car, with a line to its front.
function outline({ pose }, { length, width, wheelbase }) {
  const front = (length + wheelbase) / 2, rear = (wheelbase - length) / 2, side = width / 2;
  return { kind: "line", color: "then", size: 2, points: onMap([wheelbase, 0, front, 0, front, side, rear, side, rear, -side, front, -side, front, 0], pose) };
}

// The car from above, with its front wheels as they are steered.
function drawCar({ pose, steering, touching }, { length, width, wheelbase }) {
  const front = (length + wheelbase) / 2, rear = (wheelbase - length) / 2, side = width / 2;
  const shapes = [{ kind: "area", color: touching ? "touching" : "car", points: onMap([front, side, rear, side, rear, -side, front, -side], pose) }];
  const tire = 0.16 * wheelbase, inside = 0.8 * side;
  for (const [x, angle] of [[0, 0], [wheelbase, steering]]) {
    const dx = tire * Math.cos(angle), dy = tire * Math.sin(angle);
    for (const y of [inside, -inside]) {
      shapes.push({ kind: "line", color: "car-detail", size: 2, points: onMap([x - dx, y - dy, x + dx, y + dy], pose) });
    }
  }
  return shapes;
}
