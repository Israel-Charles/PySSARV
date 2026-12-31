// The strip under the map: the speed over the whole run, and when something happened.

import { color, onColorChange, paint } from "./color.js";
import { $, duration, fixed } from "./page.js";
import { hideTip, showTip } from "./tips.js";

const NEAR = 7; // pixels
const LOOKS = {
  contact: { paint: "danger", place: "top" },
  failed: { paint: "danger", place: "top" },
  mark: { paint: "start", place: "top" },
  lap: { paint: "wall", place: "line" },
  change: { paint: "faint", place: "bottom" },
  differs: { paint: "now", place: "bottom" },
};

export class Timeline {
  #run = null;
  #events = [];

  constructor(seek) {
    this.canvas = $("strip");
    new ResizeObserver(() => this.#draw()).observe(this.canvas);
    onColorChange(() => this.#draw());
    $("seek").addEventListener("input", () => seek($("seek").valueAsNumber));
    $("timeline").addEventListener("pointermove", (event) => this.#explain(event));
    $("timeline").addEventListener("pointerleave", hideTip);
  }

  open(run, events) {
    this.#run = run;
    this.#events = events;
    $("seek").max = run.seconds;
    this.#draw();
  }

  show(time) {
    $("seek").value = time;
    $("seek").setAttribute("aria-valuetext", `${fixed(time, 2)} seconds`);
    $("moment").textContent = `${fixed(time, 2)} of ${duration(this.#run.seconds)}`;
  }

  #explain(event) {
    if (!this.#run) return;
    const { left, top, width } = this.canvas.getBoundingClientRect(), x = event.clientX - left;
    const near = this.#events.filter((one) => Math.abs((one.time / this.#run.seconds) * width - x) < NEAR);
    const time = Math.min(Math.max((x / width) * this.#run.seconds, 0), this.#run.seconds);
    const text = near.length ? near.slice(0, 4).map((one) => `${fixed(one.time, 1)} s: ${one.text}`).join("; ") : `${fixed(time, 1)} s`;
    showTip(text, event.clientX + 10, top - 34);
  }

  #draw() {
    const { canvas } = this, ratio = devicePixelRatio;
    canvas.width = Math.round(canvas.clientWidth * ratio);
    canvas.height = Math.round(canvas.clientHeight * ratio);
    if (!this.#run || !canvas.width) return;
    const c = canvas.getContext("2d"), { width, height } = canvas;
    const at = (time) => (time / this.#run.seconds) * width;
    const state = this.#run.state;
    if (state) {
      const top = Math.max(1, ...downTo(state.speed, 400).map(Math.abs)), floor = height - 5 * ratio;
      c.fillStyle = color("--line");
      c.beginPath();
      c.moveTo(at(state.time[0]), floor);
      const every = Math.max(1, Math.floor(state.time.length / width));
      for (let i = 0; i < state.time.length; i += every) {
        c.lineTo(at(state.time[i]), floor - (Math.abs(state.speed[i]) / top) * (floor - 12 * ratio));
      }
      c.lineTo(at(state.time.at(-1)), floor);
      c.fill();
    }
    const size = 5 * ratio;
    for (const { kind, time } of this.#events) {
      const x = at(time), look = LOOKS[kind];
      c.fillStyle = c.strokeStyle = paint(look.paint);
      c.lineWidth = ratio;
      if (look.place === "line") {
        c.setLineDash([2 * ratio, 3 * ratio]);
        c.beginPath();
        c.moveTo(x, 0);
        c.lineTo(x, height);
        c.stroke();
        c.setLineDash([]);
      } else if (look.place === "bottom") {
        c.fillRect(x - ratio, height - 4 * ratio, 2 * ratio, 4 * ratio);
      } else if (kind === "mark") { // a flag
        c.fillRect(x, 0, ratio, height - 5 * ratio);
        c.fillRect(x, 0, 1.6 * size, size);
      } else {
        c.beginPath();
        for (const [dx, y] of [[-size, 0], [size, 0], [0, 1.6 * size]]) c.lineTo(x + dx, y);
        c.fill();
      }
    }
  }
}

// At most about so many of the numbers, evenly.
function downTo(numbers, count) {
  const every = Math.max(1, Math.floor(numbers.length / count));
  return Array.from({ length: Math.ceil(numbers.length / every) }, (_, i) => numbers[i * every]);
}
