// Controls built from the parameters a module declares.

import { explain } from "./tips.js";

const PRESSES = 18; // at least, from the lowest value to the highest
const HOLD_MS = 400, REPEAT_MS = 80; // a button that is held goes on

export class ParamControls {
  #rows = new Map();

  // `change(name, value)` is called with each new value.
  constructor(parent, infos, change) {
    parent.replaceChildren(...infos.map((info) => this.#row(info, change)));
  }

  values() {
    return Object.fromEntries([...this.#rows].map(([name, row]) => [name, row.read()]));
  }

  // Show the values in use, except where someone is editing.
  show(values) {
    for (const [name, value] of Object.entries(values)) {
      const row = this.#rows.get(name);
      if (row && !row.busy()) row.write(value);
    }
  }

  #row(info, change) {
    const row = document.createElement("div");
    row.className = "param";
    const label = document.createElement("label");
    label.textContent = info.name === "rate_hz" ? "rate" : info.name.replaceAll("_", " ");
    if (info.unit) label.append(Object.assign(document.createElement("small"), { textContent: ` ${info.unit}` }));
    const help = info.min === null ? info.help : `${info.help} From ${info.min} to ${info.max}.`;
    explain(label, `${help} Default: ${info.default}.`);
    const id = `param-${crypto.getRandomValues(new Uint32Array(1))[0]}`;
    label.htmlFor = id;
    const control = info.kind === "bool" ? checkbox(info)
      : info.kind === "choice" ? choice(info)
      : info.kind === "text" ? text(info) : number(info);
    let touched = -Infinity;
    const changed = () => {
      touched = performance.now();
      const value = control.read();
      if (value !== null) change(info.name, value);
    };
    control.main.id = id;
    control.main.setAttribute("aria-description", label.dataset.tip);
    control.listen(changed);
    row.append(label, ...control.parts);
    control.write(info.value);
    this.#rows.set(info.name, {
      ...control,
      busy: () => performance.now() - touched < 600 || document.activeElement === control.typed,
    });
    return row;
  }
}

function number(info) {
  const typed = Object.assign(document.createElement("input"), { type: "number", step: "any" });
  if (info.min !== null) typed.min = info.min;
  if (info.max !== null) typed.max = info.max;
  const whole = info.kind === "int";
  const read = () => (typed.value === "" || !typed.checkValidity() ? null : tidy(typed.valueAsNumber));
  const tidy = (value) => (whole ? Math.round(value) : Number(value.toPrecision(6)));
  // Rates and seeds span too much for a slider to be of use, or for large steps.
  const spans = info.min !== null && info.max !== null && info.name !== "rate_hz" && info.max - info.min < 5000;
  const step = spans ? stepOf(info.max - info.min, whole) : 1;
  let slider = null, changed = () => {};
  const press = (way) => {
    const from = read();
    if (from === null) return;
    const to = tidy(Math.min(info.max ?? Infinity, Math.max(info.min ?? -Infinity, from + way * step)));
    if (to === from) return;
    typed.value = to;
    if (slider) slider.value = to;
    changed();
  };
  typed.addEventListener("keydown", (event) => {
    const way = { ArrowUp: 1, ArrowDown: -1 }[event.key];
    if (!way) return;
    event.preventDefault();
    press(way);
  });
  typed.addEventListener("wheel", () => typed.blur()); // it scrolls the panel instead
  const box = Object.assign(document.createElement("span"), { className: "stepper" });
  box.append(stepButton("\u2212", () => press(-1)), typed, stepButton("+", () => press(1)));
  const parts = [box];
  if (spans) {
    slider = Object.assign(document.createElement("input"), { type: "range", min: info.min, max: info.max });
    slider.step = info.step ?? (whole ? 1 : (info.max - info.min) / 200);
    slider.tabIndex = -1;
    slider.setAttribute("aria-hidden", "true");
    parts.unshift(slider);
  }
  return {
    main: typed, typed, parts, read,
    write: (value) => {
      typed.value = tidy(value);
      if (slider) slider.value = value;
    },
    listen: (call) => {
      changed = call;
      typed.addEventListener("change", () => {
        if (slider) slider.value = typed.value;
        changed();
        typed.blur();
      });
      slider?.addEventListener("input", () => {
        typed.value = tidy(slider.valueAsNumber);
        changed();
      });
    },
  };
}

// The largest round step that is small enough: 1, 2 or 5, and some zeros.
function stepOf(span, whole) {
  const largest = (span / PRESSES) * (1 + 1e-9), power = 10 ** Math.floor(Math.log10(largest));
  const step = [5, 2, 1].find((digit) => digit * power <= largest) * power;
  return whole ? Math.max(1, step) : step;
}

// For a pointer. The arrow keys do the same in the field.
function stepButton(textContent, press) {
  const button = Object.assign(document.createElement("button"), { type: "button", textContent, tabIndex: -1 });
  button.setAttribute("aria-hidden", "true");
  let timer = 0, repeated = false;
  const stop = () => clearTimeout(timer);
  const repeat = () => {
    if (button.matches(":disabled") || !button.isConnected) return;
    repeated = true;
    press();
    timer = setTimeout(repeat, REPEAT_MS);
  };
  button.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    stop();
    repeated = false;
    timer = setTimeout(repeat, HOLD_MS);
  });
  for (const end of ["pointerup", "pointerleave", "pointercancel"]) button.addEventListener(end, stop);
  button.addEventListener("mousedown", (event) => event.preventDefault()); // so that the keys still drive
  button.addEventListener("click", () => {
    if (!repeated) press();
    repeated = false;
  });
  return button;
}

function checkbox() {
  const box = Object.assign(document.createElement("input"), { type: "checkbox" });
  return {
    main: box, typed: null, parts: [box],
    read: () => box.checked,
    write: (value) => { box.checked = value; },
    listen: (changed) => box.addEventListener("change", changed),
  };
}

function choice(info) {
  const select = document.createElement("select");
  select.append(...info.choices.map((option) => new Option(option)));
  return {
    main: select, typed: select, parts: [select],
    read: () => info.choices[select.selectedIndex],
    write: (value) => { select.selectedIndex = info.choices.indexOf(value); },
    listen: (changed) => select.addEventListener("change", () => { changed(); select.blur(); }),
  };
}

function text() {
  const typed = document.createElement("input");
  return {
    main: typed, typed, parts: [typed],
    read: () => typed.value,
    write: (value) => { typed.value = value; },
    listen: (changed) => typed.addEventListener("change", () => { changed(); typed.blur(); }),
  };
}
