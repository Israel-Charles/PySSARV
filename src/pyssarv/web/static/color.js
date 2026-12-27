// Turns a color from the stylesheet into one that a canvas understands.

const probe = document.createElement("i");
probe.hidden = true;
document.documentElement.append(probe);

const found = new Map();
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => found.clear());

// `name` is a variable, such as "--line", or any CSS color.
export function color(name) {
  if (!found.has(name)) {
    probe.style.color = "";
    probe.style.color = name.startsWith("--") ? `var(${name}, currentColor)` : name;
    found.set(name, getComputedStyle(probe).color);
  }
  return found.get(name);
}
