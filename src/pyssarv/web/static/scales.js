// The key to the colors of dots: which value has which color.

import { along } from "./color.js";

let shown = "";

// Adds a row to the `list` for each scale that the visible layers use.
export function showScales(list, layers) {
  const scales = new Map();
  for (const { shapes, shown: visible } of layers.values()) {
    for (const { color } of visible ? shapes : []) {
      if (typeof color === "string") continue;
      const { values, ...scale } = color;
      scales.set(JSON.stringify(scale), scale);
    }
  }
  const now = [...scales.keys()].join();
  if (now === shown) return;
  shown = now;
  for (const old of list.querySelectorAll(".scale")) old.remove();
  list.append(...[...scales.values()].map(row));
}

function row(scale) {
  const line = document.createElement("div"), name = document.createElement("dt"), key = document.createElement("dd");
  line.className = "scale";
  name.textContent = scale.unit ? `${scale.label}, ${scale.unit}` : scale.label;
  const colors = document.createElement("i"), marks = document.createElement("i");
  colors.className = "colors";
  marks.className = "marks";
  marks.append(...round(scale).map((value) => {
    const mark = document.createElement("span");
    mark.textContent = value;
    mark.style.left = `${100 * along(scale, value)}%`;
    return mark;
  }));
  key.append(colors, marks);
  line.append(name, key);
  return line;
}

// Round values on the scale, few enough to fit.
function round({ low, high, log }) {
  const values = [];
  if (log) {
    for (let ten = Math.floor(Math.log10(low)); ten <= Math.log10(high); ten++) {
      for (const digit of [1, 2, 5]) values.push(Number((digit * 10 ** ten).toPrecision(1)));
    }
  } else {
    const rough = (high - low) / 4, ten = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 5, 10].map((digit) => digit * ten).find((one) => one >= rough);
    for (let i = Math.ceil(low / step); i * step <= high; i++) values.push(Number((i * step).toPrecision(6)));
  }
  return values.filter((value) => value >= low && value <= high);
}
