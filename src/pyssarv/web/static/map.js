// The map and everything drawn on it. Positions are in meters, with y pointing up.

import { color } from "./color.js";

const NEAREST = 5, FARTHEST = 400; // pixels per meter
const PALETTE = new Set(["floor", "solid", "wall", "faint", "start", "car", "car-detail", "lidar", "touching"]);
const LAYER_NAMES = { map: "Walls", start: "Start line", centerline: "Centerline" };

export class MapView {
  layers = new Map(); // name: { shapes, shown }
  #track = null;
  #picture = null;
  #scale = 60;
  #middle = [0, 0];
  #pose = null;
  #pointers = new Map();
  #placing = null;
  #waiting = false;

  constructor(canvas, on) {
    this.canvas = canvas;
    this.on = on; // follow(following), layers(), place(x, y, heading)
    this.following = true;
    for (const name in LAYER_NAMES) this.layers.set(name, { shapes: [], shown: true });
    new ResizeObserver(() => this.#resize()).observe(canvas);
    canvas.addEventListener("wheel", (event) => this.#wheel(event), { passive: false });
    canvas.addEventListener("pointerdown", (event) => this.#down(event));
    canvas.addEventListener("pointermove", (event) => this.#move(event));
    for (const type of ["pointerup", "pointercancel"]) {
      canvas.addEventListener(type, (event) => this.#up(event));
    }
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => this.#paintPicture());
  }

  label(layer) {
    return LAYER_NAMES[layer] ?? layer[0].toUpperCase() + layer.slice(1);
  }

  async setTrack(track) {
    const image = await createImageBitmap(new Blob([track.image], { type: "image/png" }));
    const isNew = track.name !== this.#track?.name;
    this.#track = { ...track, bitmap: image };
    this.#paintPicture();
    const line = track.start_line?.flat();
    this.layers.get("start").shapes = line ? [{ kind: "line", color: "start", size: 3, points: line }] : [];
    const center = track.centerline;
    this.layers.get("centerline").shapes = center
      ? [{ kind: "line", color: "faint", size: 1, points: [...center, center[0], center[1]] }] : [];
    if (isNew) this.showAll(true);
    this.redraw();
  }

  update(frame) {
    this.#pose = frame.state?.pose ?? null;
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

  follow(following) {
    this.following = following;
    if (following && this.#scale < 40) this.#scale = 60;
    this.on.follow(following);
    this.redraw();
  }

  // Fit the map to the window. Keeps following afterwards if `thenFollow`.
  showAll(thenFollow = false) {
    if (!this.#track) return;
    const { width, height, resolution } = this.#track;
    this.#middle = this.#toMap(width / 2, height / 2);
    const { clientWidth, clientHeight } = this.canvas;
    this.#scale = 0.94 * Math.min(clientWidth / width, clientHeight / height) / resolution;
    if (!thenFollow) this.follow(false);
    else if (this.following) this.#scale = Math.max(this.#scale, 60);
    this.redraw();
  }

  zoom(factor, at = null) {
    const { clientWidth, clientHeight } = this.canvas;
    const [x, y] = at && !this.following ? at : [clientWidth / 2, clientHeight / 2];
    const before = this.#fromScreen(x, y);
    this.#scale = Math.min(FARTHEST, Math.max(NEAREST, this.#scale * factor));
    const after = this.#fromScreen(x, y);
    this.#middle = [this.#middle[0] + before[0] - after[0], this.#middle[1] + before[1] - after[1]];
    this.redraw();
  }

  // The next press and drag on the map gives a pose.
  startPlacing(on) {
    this.#placing = on ? {} : null;
    this.canvas.classList.toggle("placing", on);
    this.redraw();
  }

  redraw() {
    if (this.#waiting) return;
    this.#waiting = true;
    requestAnimationFrame(() => {
      this.#waiting = false;
      this.#draw();
    });
  }

  #draw() {
    const c = this.canvas.getContext("2d");
    const ratio = devicePixelRatio;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = paint("solid");
    c.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (this.following && this.#pose) this.#middle = [this.#pose[0], this.#pose[1]];
    const s = this.#scale * ratio;
    const left = this.canvas.width / 2 - this.#middle[0] * s;
    const top = this.canvas.height / 2 + this.#middle[1] * s;
    const x = (value) => left + value * s, y = (value) => top - value * s;

    if (this.#picture && this.layers.get("map").shown) {
      const { origin: [ox, oy, heading], resolution } = this.#track;
      c.translate(x(ox), y(oy));
      c.rotate(-heading);
      c.scale(resolution * s, resolution * s);
      c.imageSmoothingEnabled = false;
      c.drawImage(this.#picture, 0, -this.#picture.height);
      c.setTransform(1, 0, 0, 1, 0, 0);
    }
    c.lineCap = c.lineJoin = "round";
    for (const layer of this.layers.values()) {
      if (layer.shown) for (const shape of layer.shapes) this.#shape(c, shape, x, y, ratio);
    }
    if (this.#placing?.from) this.#arrow(c, x, y, ratio);
  }

  #shape(c, { kind, points, color, size }, x, y, ratio) {
    c.fillStyle = c.strokeStyle = paint(color);
    if (kind === "dots") {
      const width = size * ratio;
      for (let i = 0; i < points.length; i += 2) {
        c.fillRect(x(points[i]) - width / 2, y(points[i + 1]) - width / 2, width, width);
      }
      return;
    }
    c.beginPath();
    for (let i = 0; i < points.length; i += 2) c.lineTo(x(points[i]), y(points[i + 1]));
    if (kind === "area") {
      c.closePath();
      c.fill();
    } else {
      c.lineWidth = size * ratio;
      c.stroke();
    }
  }

  #arrow(c, x, y, ratio) {
    const { from, heading } = this.#placing;
    c.strokeStyle = paint("car");
    c.lineWidth = 3 * ratio;
    const tip = [from[0] + Math.cos(heading), from[1] + Math.sin(heading)];
    c.beginPath();
    c.moveTo(x(from[0]), y(from[1]));
    c.lineTo(x(tip[0]), y(tip[1]));
    for (const turn of [2.6, -2.6]) {
      c.moveTo(x(tip[0]), y(tip[1]));
      c.lineTo(x(tip[0] + 0.3 * Math.cos(heading + turn)), y(tip[1] + 0.3 * Math.sin(heading + turn)));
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
    this.canvas.width = Math.round(this.canvas.clientWidth * devicePixelRatio);
    this.canvas.height = Math.round(this.canvas.clientHeight * devicePixelRatio);
    this.redraw();
  }

  #toMap(column, row) {
    const { origin: [ox, oy, heading], resolution } = this.#track;
    const x = column * resolution, y = row * resolution;
    const c = Math.cos(heading), s = Math.sin(heading);
    return [ox + c * x - s * y, oy + s * x + c * y];
  }

  #fromScreen(x, y) {
    const { clientWidth, clientHeight } = this.canvas;
    return [
      this.#middle[0] + (x - clientWidth / 2) / this.#scale,
      this.#middle[1] - (y - clientHeight / 2) / this.#scale,
    ];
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
    } else if (now[0] !== before[0] || now[1] !== before[1]) {
      if (this.following) this.follow(false);
      this.#middle[0] -= (now[0] - before[0]) / this.#scale;
      this.#middle[1] += (now[1] - before[1]) / this.#scale;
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

function paint(name) {
  return color(PALETTE.has(name) ? `--map-${name}` : name);
}
