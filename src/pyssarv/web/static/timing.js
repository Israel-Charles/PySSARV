// How often everything runs, and how well it keeps up.

import { color } from "./color.js";
import { explain, hideTip, showTip } from "./tips.js";

const LATE_LIMIT_MS = 5;
const TICK_S = 0.1;

export class TimingTable {
  #rows = new Map();

  constructor(body) {
    this.body = body;
  }

  update(status) {
    const frozen = status.speed === 0;
    for (const module of status.modules) {
      if (!this.#rows.has(module.slot)) this.#rows.set(module.slot, this.#add(module.slot));
      const { cells, strip, name } = this.#rows.get(module.slot);
      const [mark, text] = verdict(module, frozen);
      name.textContent = module.entry === module.slot ? module.slot : `${module.slot}: ${module.entry}`;
      cells.name.className = mark;
      explain(cells.name, text);
      cells.name.setAttribute("aria-label", `${name.textContent}, ${text}`);
      cells.rate.replaceChildren(frozen ? "0" : fixed(module.actual_hz, 1), faint(` of ${module.target_hz}`));
      cells.late.textContent = fixed(module.late_ms.p99, 2);
      cells.step.textContent = fixed(module.step_ms.median, 2);
      cells.slow.textContent = fixed(module.step_ms.p99, 2);
      cells.load.textContent = `${fixed(100 * (frozen ? 0 : module.load), 1)}%`;
      cells.skipped.textContent = module.skipped;
      strip.data = { module, span: status.timeline_s, speed: status.speed };
      draw(strip);
    }
  }

  #add(slot) {
    const row = this.body.insertRow();
    const cells = {};
    for (const name of ["name", "rate", "late", "step", "slow", "load", "skipped"]) cells[name] = row.insertCell();
    const name = document.createElement("span");
    cells.name.append(name);
    const strip = document.createElement("canvas");
    strip.setAttribute("aria-hidden", "true"); // the other columns say the same in numbers
    const cell = row.insertCell();
    cell.className = "strip";
    cell.append(strip);
    strip.addEventListener("pointermove", (event) => this.#hover(event, strip, slot));
    strip.addEventListener("pointerleave", hideTip);
    return { cells, strip, name };
  }

  #hover(event, strip, slot) {
    const { module, span } = strip.data ?? {};
    if (!module?.starts.length) return;
    const at = (event.offsetX / strip.clientWidth - 1) * span;
    let nearest = 0;
    module.starts.forEach((start, i) => {
      if (Math.abs(start - at) < Math.abs(module.starts[nearest] - at)) nearest = i;
    });
    const before = nearest ? module.starts[nearest] - module.starts[nearest - 1] : null;
    showTip(`${slot}: took ${fixed(1000 * module.lengths[nearest], 2)} ms`
      + (before ? `, started ${fixed(1000 * before, 1)} ms after the one before` : ""), event.clientX + 12, event.clientY - 36);
  }
}

// Topic rates come from how much each count grew.
export class TopicTable {
  #history = [];
  #rows = new Map();

  constructor(body) {
    this.body = body;
  }

  update(status) {
    this.#history.push(status);
    const old = this.#history.find((one) => status.now - one.now <= 1.5) ?? status;
    this.#history = this.#history.slice(this.#history.indexOf(old)).slice(-20);
    if (this.body.closest("[hidden]")) return;
    for (const topic of status.topics) {
      if (!this.#rows.has(topic.name)) this.#rows.set(topic.name, this.#add(topic));
      const [, writer, hz, age] = this.#rows.get(topic.name).cells;
      writer.textContent = topic.writer ?? "nobody";
      hz.textContent = fixed(this.rate(topic.name), 1);
      age.textContent = topic.age === null ? "never" : fixed(1000 * topic.age, 0);
    }
    for (const [name, row] of this.#rows) {
      if (status.topics.some((topic) => topic.name === name)) continue;
      row.remove();
      this.#rows.delete(name);
    }
  }

  // How many times per second a topic was written lately.
  rate(name) {
    const [old, now] = [this.#history[0], this.#history.at(-1)];
    const count = (status) => status.topics.find((topic) => topic.name === name)?.count ?? 0;
    return now && now.now > old.now ? (count(now) - count(old)) / (now.now - old.now) : 0;
  }

  #add(topic) {
    const row = this.body.insertRow();
    for (let i = 0; i < 4; i++) row.insertCell();
    row.cells[0].textContent = topic.name;
    explain(row.cells[0], `Carries ${topic.type}`);
    return row;
  }
}

function verdict(module, frozen) {
  if (module.state === "failed") return ["bad", `stopped: ${module.error}`];
  if (module.state === "paused") return ["idle", "paused"];
  if (frozen) return ["idle", "time is frozen"];
  if (module.steps > 5 && module.actual_hz < 0.95 * module.target_hz) return ["warn", "slower than asked"];
  if (module.late_ms.p99 > LATE_LIMIT_MS) return ["warn", `often more than ${LATE_LIMIT_MS} ms late`];
  return ["good", "on time"];
}

function draw(strip) {
  if (!strip.clientWidth) return; // the panel is hidden
  const { module, span, speed } = strip.data;
  const ratio = devicePixelRatio, width = strip.clientWidth, height = strip.clientHeight;
  strip.width = width * ratio;
  strip.height = height * ratio;
  const c = strip.getContext("2d");
  c.scale(ratio, ratio);
  c.fillStyle = color("--line");
  for (let t = TICK_S; t < span - 1e-6; t += TICK_S) c.fillRect(width * (1 - t / span), 0, 1, height);
  c.fillStyle = color("--data");
  module.starts.forEach((start, i) => {
    // Steps take computer time, and the strip shows simulated time.
    const length = Math.max(2, (width * module.lengths[i] * speed) / span);
    c.fillRect(width * (1 + start / span), 3, length, height - 6);
  });
}

export function fixed(value, digits) {
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function faint(text) {
  return Object.assign(document.createElement("small"), { textContent: text });
}
