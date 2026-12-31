// Two runs over each other, as lines over time: what happened, and what was tried.

import { color, onColorChange, paint } from "./color.js";
import { $, fixed, make } from "./page.js";
import { hideTip, showTip } from "./tips.js";

const DEGREES = 180 / Math.PI;
const ROWS = [
  { name: "speed", unit: "m/s", digits: 2, scale: 1, least: 1 },
  { name: "steering", unit: "\u00b0", digits: 1, scale: DEGREES, least: 10, about: "left is up" },
];

export class Charts {
  #run = null;
  #canvases = [];
  #seeking = false;

  // `seek(time)` is called when someone presses or drags on a chart.
  constructor(seek) {
    this.seek = seek;
    this.parent = $("charts");
    this.head = make("i", { className: "head" });
    this.pointer = make("i", { className: "pointer", hidden: true });
    const plots = $("plots");
    this.#canvases = ROWS.map(() => make("canvas"));
    plots.append(...this.#canvases, this.head, this.pointer);
    new ResizeObserver(() => this.#draw()).observe(plots);
    onColorChange(() => this.#draw());
    plots.addEventListener("pointerdown", (event) => {
      plots.setPointerCapture(event.pointerId);
      this.#seeking = true;
      this.seek(this.#timeAt(event));
    });
    plots.addEventListener("pointermove", (event) => {
      if (this.#seeking) this.seek(this.#timeAt(event));
      this.#explain(event);
    });
    for (const type of ["pointerup", "pointercancel"]) plots.addEventListener(type, () => { this.#seeking = false; });
    plots.addEventListener("pointerleave", () => {
      this.pointer.hidden = true;
      hideTip();
    });
  }

  // Only a run that tried another one again has two of everything.
  open(run) {
    const { before } = run;
    this.#run = before?.state && run.state ? {
      seconds: run.seconds,
      then: run.decides_only ? before.asked : before.state,
      now: run.decides_only ? run.asked : run.state,
      asked: run.decides_only ? " asked for" : "",
    } : null;
    this.parent.hidden = !this.#run;
    if (!this.#run) return;
    ROWS.forEach(({ name }, i) => {
      this.#canvases[i].setAttribute("role", "img");
      this.#canvases[i].setAttribute("aria-label", `${this.#titleOf(name)} over time, then and now. The table under This run has the numbers.`);
    });
    this.#draw();
  }

  show(time) {
    if (this.#run) this.head.style.left = `${(100 * time) / this.#run.seconds}%`;
  }

  #titleOf(name) {
    return `${name[0].toUpperCase()}${name.slice(1)}${this.#run.asked}`;
  }

  #timeAt(event) {
    const { left, width } = $("plots").getBoundingClientRect();
    return Math.min(Math.max((event.clientX - left) / width, 0), 1) * this.#run.seconds;
  }

  #explain(event) {
    if (!this.#run) return;
    const time = this.#timeAt(event), { left, top, width } = $("plots").getBoundingClientRect();
    const words = ROWS.map(({ name, unit, digits, scale }) => {
      const [then, now] = [this.#run.then, this.#run.now].map((one) => withUnit(scale * valueAt(one, name, time), digits, unit));
      return `${name} ${then} then, ${now} now`;
    });
    this.pointer.hidden = false;
    this.pointer.style.left = `${event.clientX - left}px`;
    showTip(`${fixed(time, 2)} s: ${words.join("; ")}`, Math.min(event.clientX + 10, left + width - 200), top - 34);
  }

  #draw() {
    if (!this.#run) return;
    ROWS.forEach((row, i) => this.#drawRow(this.#canvases[i], row));
  }

  #drawRow(canvas, { name, unit, scale, least, about }) {
    const ratio = devicePixelRatio;
    canvas.width = Math.round(canvas.clientWidth * ratio);
    canvas.height = Math.round(canvas.clientHeight * ratio);
    if (!canvas.width) return;
    const { then, now, seconds } = this.#run, { width, height } = canvas, c = canvas.getContext("2d");
    const lines = [then, now].map((one) => perPixel(one, name, scale, seconds, Math.ceil(width / ratio)));
    let low = 0, high = 0;
    for (const line of lines) for (const { from, to } of line) [low, high] = [Math.min(low, from), Math.max(high, to)];
    if (high - low < least) [low, high] = [low < 0 ? Math.min(low, -least / 2) : low, Math.max(high, low + least)];
    const top = 15 * ratio, bottom = height - 4 * ratio;
    const y = (value) => bottom - ((value - low) / (high - low)) * (bottom - top);
    c.font = `${11 * ratio}px system-ui, sans-serif`;
    c.lineWidth = ratio;
    c.strokeStyle = color("--line");
    for (const value of new Set([low, 0, high])) {
      c.beginPath();
      c.moveTo(0, Math.round(y(value)) + 0.5);
      c.lineTo(width, Math.round(y(value)) + 0.5);
      c.stroke();
    }
    c.lineWidth = 2 * ratio;
    c.lineJoin = "round";
    ["then", "now"].forEach((which, i) => {
      c.strokeStyle = paint(which);
      c.beginPath();
      for (const { x, first, from, to, last } of lines[i]) for (const value of [first, from, to, last]) c.lineTo(x * ratio, y(value));
      c.stroke();
    });
    c.fillStyle = color("--quiet");
    c.fillText(`${this.#titleOf(name)}, ${unit}${about ? `, ${about}` : ""}`, 2 * ratio, 10 * ratio);
    c.textAlign = "right";
    const digits = high - low < 5 ? 1 : 0;
    c.fillText(`${withoutSign(fixed(low, digits))} to ${withUnit(high, digits, unit)}`, width - 2 * ratio, 10 * ratio);
  }
}

function withUnit(value, digits, unit) {
  return `${withoutSign(fixed(value, digits))}${unit === "\u00b0" ? unit : ` ${unit}`}`;
}

// Zero has no sign.
function withoutSign(text) {
  return /[1-9]/.test(text) ? text : text.replace("-", "");
}

function valueAt({ time: times, ...columns }, name, time) {
  let low = 0, high = times.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (times[middle] <= time + 1e-4) low = middle + 1;
    else high = middle;
  }
  return columns[name][Math.max(low - 1, 0)];
}

// The values that fall on each pixel, so that no short peak is lost.
function perPixel({ time: times, ...columns }, name, scale, seconds, width) {
  const values = columns[name], line = [];
  for (let i = 0; i < times.length; i++) {
    const x = Math.floor((times[i] / seconds) * width), value = scale * values[i], last = line.at(-1);
    if (last?.x === x) Object.assign(last, { from: Math.min(last.from, value), to: Math.max(last.to, value), last: value });
    else line.push({ x, first: value, from: value, to: value, last: value });
  }
  return line;
}
