// The map and everything drawn on it. Positions are in meters, with y pointing up.

import { onColorChange, paint, painter } from "./color.js";
import { BEHIND, CAMERAS, HIGHEST, LOWEST, drawView, ring } from "./view3d.js";
import { traceWalls } from "./walls.js";

const NEAREST = 5, FARTHEST = 400; // pixels per meter
const FULL_TURN = 2 * Math.PI;
const TWIST = 0.15; // radians that two fingers turn before the map does
const LAYER_NAMES = { map: "Walls", start: "Start line", centerline: "Centerline" };

export class MapView {
  layers = new Map(); // name: { shapes, shown }
  mode = "follow"; // the car, or "free" to look around, or one of the CAMERAS
  drawn = 0; // frames since someone set this to zero
  car = null; // its measurements: { length, width, wheelbase, lidar_forward, max_steering }
  #track = null;
  #picture = null;
  #grid = null;
  #walls = null; // made from the grid when a camera first needs them
  #angle = 0; // how far the map is turned on the screen, counter-clockwise
  #before = "follow"; // the mode to go back to from the cameras
  #carUp = false; // turn the map so that the car always faces up
  #whole = false; // keep the whole map in the window
  #fields = Object.fromEntries(Object.entries(CAMERAS).map(([name, { field }]) => [name, field]));
  #orbit = { ...BEHIND }; // where the chase camera is
  #scale = 60;
  #middle = [0, 0];
  #pose = null;
  #steering = 0;
  #pointers = new Map();
  #twist = 0;
  #placing = null;
  #waiting = false;

  // `mini` shows the whole map while the canvas shows what a camera sees.
  constructor(canvas, mini, on) {
    this.canvas = canvas;
    this.mini = mini;
    this.on = on; // view({ mode, carUp, angle }), layers(), place(x, y, heading)
    for (const name in LAYER_NAMES) this.layers.set(name, { shapes: [], shown: true });
    new ResizeObserver(() => this.#resize()).observe(canvas);
    canvas.addEventListener("wheel", (event) => this.#wheel(event), { passive: false });
    canvas.addEventListener("pointerdown", (event) => this.#down(event));
    canvas.addEventListener("pointermove", (event) => this.#move(event));
    for (const type of ["pointerup", "pointercancel"]) {
      canvas.addEventListener(type, (event) => this.#up(event));
    }
    onColorChange(() => this.#paintPicture());
  }

  label(layer) {
    return LAYER_NAMES[layer] ?? layer[0].toUpperCase() + layer.slice(1).replaceAll("_", " ");
  }

  async setTrack(track) {
    const image = await createImageBitmap(new Blob([track.image], { type: "image/png" }));
    const isNew = track.name !== this.#track?.name;
    this.#track = { ...track, bitmap: image };
    this.#walls = null;
    this.#paintPicture();
    const line = track.start_line?.flat();
    this.layers.get("start").shapes = line ? [{ kind: "line", color: "start", size: 3, points: line }] : [];
    const center = track.centerline;
    this.layers.get("centerline").shapes = center
      ? [{ kind: "line", color: "faint", size: 1, points: [...center, center[0], center[1]] }] : [];
    if (isNew && this.mode === "free") this.showAll();
    this.redraw();
  }

  // Forget what other layers show, and leave them out of the list. The switches of these stay.
  keep(names) {
    for (const [name, layer] of this.layers) {
      if (name in LAYER_NAMES) continue;
      if (names.includes(name)) layer.shapes = [];
      else this.layers.delete(name);
    }
    this.on.layers();
  }

  // `state` is left out when only layers change.
  update(frame) {
    if ("state" in frame) {
      this.#pose = frame.state?.pose ?? null;
      this.#steering = frame.state?.steering ?? 0;
    }
    for (const [name, shapes] of Object.entries(frame.layers)) {
      const layer = this.layers.get(name);
      if (layer) {
        layer.shapes = shapes;
      } else {
        this.layers.set(name, { shapes, shown: true });
        this.on.layers();
      }
    }
    this.redraw();
  }

  // Look through one of the CAMERAS, or go back to the map when it is on already.
  through(camera) {
    if (!this.#inside()) this.#before = this.mode;
    this.mode = camera === this.mode ? this.#before : camera;
    this.#orbit = { ...BEHIND };
    this.#changed();
  }

  // The first camera, then the next ones, then the map.
  nextCamera() {
    const names = Object.keys(CAMERAS), at = names.indexOf(this.mode);
    this.through(names[at + 1] ?? this.mode);
  }

  #inside() {
    return this.mode in CAMERAS;
  }

  look(mode) {
    if (mode === "follow" && this.#scale < 40) this.#scale = 60;
    if (mode !== "follow") this.#endCarUp();
    this.#whole = false;
    this.mode = mode;
    this.#changed();
  }

  carUp(on) {
    if (on && this.mode !== "follow") this.look("follow");
    this.#carUp = on;
    this.#angle = 0;
    this.#changed();
  }

  // Turn the map on the screen, counter-clockwise, around the car or the point `at`.
  turn(radians, at = null) {
    this.#endCarUp();
    this.#keeping(at, () => { this.#angle = wrap(this.#angle + radians); });
    if (Math.abs(this.#angle) < 0.02) this.#angle = 0;
    this.#changed();
  }

  upright() {
    this.#carUp = false;
    this.turn(-this.#angle);
  }

  showAll() {
    if (!this.#track) return;
    this.#carUp = false;
    this.look("free");
    this.#whole = true;
    this.redraw();
  }

  zoom(factor, at = null) {
    if (this.#inside()) {
      const { narrowest, widest } = CAMERAS[this.mode];
      this.#fields[this.mode] = Math.min(widest, Math.max(narrowest, this.#fields[this.mode] / factor));
    } else {
      this.#whole = false;
      this.#keeping(at, () => { this.#scale = Math.min(FARTHEST, Math.max(NEAREST, this.#scale * factor)); });
    }
    this.redraw();
  }

  #changed() {
    this.on.view({ mode: this.mode, carUp: this.#carUp && this.mode === "follow", angle: this.#angle });
    this.redraw();
  }

  #endCarUp() {
    if (this.#carUp && !this.#inside()) this.#angle = this.#shownAngle();
    this.#carUp = false;
  }

  #shownAngle() {
    return this.#carUp && this.#pose ? Math.PI / 2 - this.#pose[2] : this.#angle;
  }

  // Change the view without moving the place on the map that is at `at` on the screen.
  #keeping(at, change) {
    if (!at || this.mode !== "free") return change();
    const before = this.#fromScreen(...at);
    change();
    const after = this.#fromScreen(...at);
    this.#middle = [this.#middle[0] + before[0] - after[0], this.#middle[1] + before[1] - after[1]];
  }

  // The next press and drag on the map gives a pose.
  startPlacing(on) {
    if (on && this.#inside()) this.look("follow");
    this.#placing = on ? {} : null;
    this.canvas.classList.toggle("placing", on);
    this.redraw();
  }

  redraw() {
    if (this.#waiting) return;
    this.#waiting = true;
    requestAnimationFrame(() => {
      this.#waiting = false;
      this.drawn++;
      this.#draw();
    });
  }

  #draw() {
    const c = this.canvas.getContext("2d");
    const ratio = devicePixelRatio;
    const inside = this.#inside() && this.#pose !== null && this.#grid !== null && this.car !== null;
    this.mini.hidden = !inside;
    if (inside) {
      this.#walls ??= traceWalls(this.#grid);
      drawView(c, ratio, this.mode, { field: this.#fields[this.mode], ...this.#orbit }, {
        grid: this.#grid, walls: this.#walls, layers: this.layers, car: this.car, pose: this.#pose, steering: this.#steering,
      });
      this.#drawMini(ratio);
      return;
    }
    if (this.mode === "follow" && this.#pose) this.#middle = [this.#pose[0], this.#pose[1]];
    if (this.#whole) [this.#middle, this.#scale] = this.#fitting(this.canvas, this.#angle);
    const scale = this.#scale * ratio;
    this.#drawMap(c, this.#middle, scale, this.#shownAngle());
    for (const layer of this.layers.values()) {
      if (layer.shown) for (const shape of layer.shapes) if (shape.kind !== "mark") this.#shape(c, shape, ratio / scale);
    }
    for (const layer of this.layers.values()) {
      if (layer.shown) for (const shape of layer.shapes) if (shape.kind === "mark") this.#shape(c, shape, ratio / scale);
    }
    if (this.#placing?.from) this.#arrow(c, ratio / scale);
  }

  // The whole map, with its lines and the car.
  #drawMini(ratio) {
    const [wide, high] = this.#size(this.#angle);
    this.mini.style.aspectRatio = wide / high;
    this.#fill(this.mini, ratio);
    const c = this.mini.getContext("2d");
    const [middle, scale] = this.#fitting(this.mini, this.#angle);
    const pixel = 1 / scale; // in meters
    this.#drawMap(c, middle, scale * ratio, this.#angle);
    for (const [name, layer] of this.layers) {
      if (!layer.shown || name === "car") continue;
      for (const shape of layer.shapes) if (shape.kind === "line") this.#shape(c, shape, pixel);
    }
    const [x, y, heading] = this.#pose;
    c.translate(x, y);
    c.rotate(heading);
    c.fillStyle = paint("car");
    c.beginPath();
    for (const [ahead, left] of [[9, 0], [-6, 6], [-3, 0], [-6, -6]]) c.lineTo(ahead * pixel, left * pixel);
    c.fill();
  }

  // Clears the canvas, draws the map image, and leaves the canvas measuring in meters on the map.
  #drawMap(c, [mx, my], scale, angle) {
    const { width, height } = c.canvas;
    const cos = scale * Math.cos(angle), sin = scale * Math.sin(angle);
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = paint("solid");
    c.fillRect(0, 0, width, height);
    c.setTransform(cos, -sin, -sin, -cos, width / 2 - cos * mx + sin * my, height / 2 + sin * mx + cos * my);
    c.lineCap = c.lineJoin = "round";
    if (!this.#picture || !this.layers.get("map").shown) return;
    const { origin: [ox, oy, heading], resolution } = this.#track;
    c.save();
    c.translate(ox, oy);
    c.rotate(heading);
    c.scale(resolution, -resolution);
    // Turned pixels look ragged, and shrunk ones lose the thin walls. Otherwise sharp ones are clearer.
    const turned = Math.abs(Math.sin(2 * (angle + heading))) > 1e-3;
    c.imageSmoothingEnabled = scale * resolution < (turned ? 12 : 1.5);
    c.drawImage(this.#picture, 0, -this.#picture.height);
    c.restore();
  }

  // `pixel` is the size of one on the screen, in meters.
  #shape(c, { kind, points, color, size }, pixel) {
    const width = size * pixel;
    if (kind === "dots") {
      const colorOf = painter(color);
      for (let i = 0; i < points.length; i += 2) {
        c.fillStyle = colorOf(i / 2);
        c.fillRect(points[i] - width / 2, points[i + 1] - width / 2, width, width);
      }
      return;
    }
    if (kind === "mark") {
      for (let i = 0; i < points.length; i += 2) ring(c, points[i], points[i + 1], width / 2, pixel, color);
      return;
    }
    c.fillStyle = c.strokeStyle = paint(color);
    c.beginPath();
    for (let i = 0; i < points.length; i += 2) c.lineTo(points[i], points[i + 1]);
    if (kind === "area") {
      c.closePath();
      c.fill();
    } else {
      c.lineWidth = width;
      c.stroke();
    }
  }

  #arrow(c, pixel) {
    const { from: [x, y], heading } = this.#placing;
    c.strokeStyle = paint("car");
    c.lineWidth = 3 * pixel;
    const tip = [x + Math.cos(heading), y + Math.sin(heading)];
    c.beginPath();
    c.moveTo(x, y);
    c.lineTo(...tip);
    for (const turn of [2.6, -2.6]) {
      c.moveTo(...tip);
      c.lineTo(tip[0] + 0.3 * Math.cos(heading + turn), tip[1] + 0.3 * Math.sin(heading + turn));
    }
    c.stroke();
  }

  // The map image in the page's colors, with a line along the walls.
  #paintPicture() {
    if (!this.#track) return;
    const { bitmap } = this.#track;
    const picture = new OffscreenCanvas(bitmap.width, bitmap.height);
    const c = picture.getContext("2d", { willReadFrequently: true });
    c.drawImage(bitmap, 0, 0);
    const image = c.getImageData(0, 0, picture.width, picture.height);
    const pixels = new Uint32Array(image.data.buffer);
    const free = Uint8Array.from(pixels, (pixel) => (pixel & 255) > 127);
    const { resolution, origin } = this.#track;
    this.#grid = { free, width: picture.width, height: picture.height, resolution, origin };
    const [floor, wall, solid] = ["floor", "wall", "solid"].map((name) => this.#pixel(c, name));
    const width = picture.width;
    for (let i = 0; i < pixels.length; i++) {
      const byFloor = free[i - 1] || free[i + 1] || free[i - width] || free[i + width];
      pixels[i] = free[i] ? floor : byFloor ? wall : solid;
    }
    c.putImageData(image, 0, 0);
    this.#picture = picture;
    this.redraw();
  }

  #pixel(c, name) {
    c.fillStyle = paint(name);
    c.fillRect(0, 0, 1, 1);
    return new Uint32Array(c.getImageData(0, 0, 1, 1).data.buffer)[0];
  }

  #resize() {
    this.#fill(this.canvas, devicePixelRatio);
    this.#draw(); // at once, since a new size clears the canvas
  }

  // Give a canvas a pixel for each one on the screen.
  #fill(canvas, ratio) {
    const width = Math.round(canvas.clientWidth * ratio), height = Math.round(canvas.clientHeight * ratio);
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
  }

  // Width and height in meters that the map takes on a screen where it is turned.
  #size(angle) {
    const { width, height, resolution, origin } = this.#track;
    const c = Math.abs(Math.cos(angle + origin[2])), s = Math.abs(Math.sin(angle + origin[2]));
    return [resolution * (c * width + s * height), resolution * (s * width + c * height)];
  }

  // The middle and the scale that show the whole map.
  #fitting({ clientWidth, clientHeight }, angle) {
    const { width, height, resolution, origin: [ox, oy, heading] } = this.#track;
    const [wide, high] = this.#size(angle);
    const x = (width * resolution) / 2, y = (height * resolution) / 2;
    const c = Math.cos(heading), s = Math.sin(heading);
    return [[ox + c * x - s * y, oy + s * x + c * y], 0.94 * Math.min(clientWidth / wide, clientHeight / high)];
  }

  #fromScreen(x, y) {
    const { clientWidth, clientHeight } = this.canvas;
    const right = (x - clientWidth / 2) / this.#scale, up = (clientHeight / 2 - y) / this.#scale;
    const angle = this.#shownAngle(), c = Math.cos(angle), s = Math.sin(angle);
    return [this.#middle[0] + c * right + s * up, this.#middle[1] - s * right + c * up];
  }

  #wheel(event) {
    event.preventDefault();
    const pixels = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
    this.zoom(Math.exp(-pixels * (event.ctrlKey ? 0.01 : 0.002)), [event.offsetX, event.offsetY]);
  }

  #down(event) {
    if (event.button !== 0) return;
    this.canvas.setPointerCapture(event.pointerId);
    if (this.#placing) {
      this.#placing = { from: this.#fromScreen(event.offsetX, event.offsetY), heading: this.#pose?.[2] ?? 0 };
      this.redraw();
    } else {
      this.#pointers.set(event.pointerId, [event.offsetX, event.offsetY]);
      this.#twist = 0;
    }
  }

  #move(event) {
    const now = [event.offsetX, event.offsetY];
    if (this.#placing?.from) {
      const { from } = this.#placing, to = this.#fromScreen(...now);
      if (Math.hypot(to[0] - from[0], to[1] - from[1]) * this.#scale > 8) {
        this.#placing.heading = Math.atan2(to[1] - from[1], to[0] - from[0]);
      }
      this.redraw();
      return;
    }
    const before = this.#pointers.get(event.pointerId);
    if (!before) return;
    const other = [...this.#pointers].find(([id]) => id !== event.pointerId)?.[1];
    this.#pointers.set(event.pointerId, now);
    if (other) {
      const apart = (point) => Math.hypot(point[0] - other[0], point[1] - other[1]);
      this.zoom(apart(now) / Math.max(apart(before), 1), other);
      if (this.#inside()) return;
      const direction = (point) => Math.atan2(other[1] - point[1], point[0] - other[0]);
      const turned = wrap(direction(now) - direction(before));
      this.#twist += turned;
      if (Math.abs(this.#twist) > TWIST) this.turn(turned, other);
    } else if (this.#inside()) {
      this.#orbit.around -= (now[0] - before[0]) / 150;
      this.#orbit.above = Math.min(HIGHEST, Math.max(LOWEST, this.#orbit.above + (now[1] - before[1]) / 150));
      this.redraw();
    } else if (event.shiftKey) {
      this.turn((before[0] - now[0]) / 150);
    } else if (now[0] !== before[0] || now[1] !== before[1]) {
      if (this.mode !== "free" || this.#whole) this.look("free");
      const from = this.#fromScreen(...before), to = this.#fromScreen(...now);
      this.#middle = [this.#middle[0] + from[0] - to[0], this.#middle[1] + from[1] - to[1]];
      this.redraw();
    }
  }

  #up(event) {
    this.#pointers.delete(event.pointerId);
    if (!this.#placing?.from) return;
    const { from, heading } = this.#placing;
    this.#placing = {}; // first, since `place` ends the placing
    if (event.type === "pointerup") this.on.place(from[0], from[1], heading);
    this.redraw();
  }
}

// The same angle, from -pi to pi.
function wrap(angle) {
  return angle - FULL_TURN * Math.round(angle / FULL_TURN);
}
