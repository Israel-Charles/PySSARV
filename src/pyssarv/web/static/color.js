// Dark and light, and colors from the stylesheet in a form that a canvas understands.

const system = matchMedia("(prefers-color-scheme: dark)");
const probe = document.createElement("i");
probe.hidden = true;
document.documentElement.append(probe);

// Names that modules may use, taken from the stylesheet.
const PALETTE = new Set([
  "floor", "solid", "wall", "raised", "top", "faint", "start", "car", "car-detail", "tire", "lidar", "touching",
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
  for (const call of listeners) call();
}
system.addEventListener("change", changed);
