// Dark and light, and colors from the stylesheet in a form that a canvas understands.

const system = matchMedia("(prefers-color-scheme: dark)");
const probe = document.createElement("i");
probe.hidden = true;
document.documentElement.append(probe);

// Names that modules may use, taken from the stylesheet.
const PALETTE = new Set([
  "floor", "solid", "wall", "raised", "top", "faint", "start", "car", "car-detail", "tire", "touching",
  "clear", "blocked", "danger", "then", "now",
]);

const found = new Map();
const listeners = [];

// `name` is a variable, such as "--line", or any CSS color.
export function color(name) {
  if (!found.has(name)) {
    probe.style.color = "";
    probe.style.color = name.startsWith("--") ? `var(${name}, currentColor)` : name;
    found.set(name, getComputedStyle(probe).color);
  }
  return found.get(name);
}

// The color of a shape: a name from the palette, or any CSS color.
export function paint(name) {
  return color(PALETTE.has(name) ? `--map-${name}` : name);
}

const SCALE = [1, 2, 3, 4, 5, 6, 7].map((step) => `--scale-${step}`);
const STEPS = 60;
let steps = [];

// How far along the colors of a scale a value is, from 0 to 1.
export function along({ low, high, log }, value) {
  const on = log ? Math.log : Number;
  return Math.min(Math.max((on(value) - on(low)) / (on(high) - on(low)), 0), 1);
}

// Gives the color of dot `i`, which is the same for all of them unless `chosen` is a scale.
export function painter(chosen) {
  if (typeof chosen === "string") {
    const one = paint(chosen);
    return () => one;
  }
  if (!steps.length) steps = Array.from({ length: STEPS + 1 }, (_, i) => between(i / STEPS));
  return (i) => steps[Math.round(along(chosen, chosen.values[i]) * STEPS)];
}

function between(share) {
  const at = share * (SCALE.length - 1), from = Math.min(Math.floor(at), SCALE.length - 2);
  const [a, b] = [from, from + 1].map((i) => color(SCALE[i]).match(/[\d.]+/g).map(Number));
  return `rgb(${a.slice(0, 3).map((value, i) => Math.round(value + (at - from) * (b[i] - value))).join(" ")})`;
}

export function isDark() {
  const chosen = document.documentElement.dataset.theme;
  return chosen ? chosen === "dark" : system.matches;
}

// Use "dark" or "light", instead of what the system asks for.
export function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  changed();
}

export function onColorChange(call) {
  listeners.push(call);
}

function changed() {
  found.clear();
  steps = [];
  for (const call of listeners) call();
}
system.addEventListener("change", changed);
