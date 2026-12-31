// Small things that both pages need.

export const $ = (id) => document.getElementById(id);

export function make(tag, properties = {}, ...children) {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...children);
  return element;
}

export function fixed(value, digits) {
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function wordsOf(name) {
  return name.replaceAll("_", " ");
}

// "12.3 s", or "2:05 min" from two minutes on.
export function duration(seconds) {
  if (seconds < 120) return `${fixed(seconds, 1)} s`;
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")} min`;
}

export function megabytes(bytes) {
  return `${fixed(bytes / 1e6, bytes < 10e6 ? 1 : 0)} MB`;
}

// Messages over the map

export function hint(text) {
  $("hint").textContent = text;
  $("hint").hidden = !text;
}

export function problem(text) {
  show(make("p", { textContent: text }), 5000);
}

// Something went well. A link can come with it.
export function notice(...content) {
  show(make("p", { className: "good" }, ...content), 8000);
}

function show(note, time) {
  $("problems").append(note);
  setTimeout(() => note.remove(), time);
}

// Tabs that show one panel at a time. Returns a function that opens one by its id.
export function startTabs() {
  const tabs = [...document.querySelectorAll("[role=tab]")];
  const open = (tab) => {
    for (const one of tabs) {
      one.setAttribute("aria-selected", one === tab);
      one.tabIndex = one === tab ? 0 : -1;
      $(one.getAttribute("aria-controls")).hidden = one !== tab;
    }
  };
  for (const [i, tab] of tabs.entries()) {
    tab.addEventListener("click", () => open(tab));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (!step) return;
      const next = tabs[(i + step + tabs.length) % tabs.length];
      open(next);
      next.focus();
    });
  }
  open(tabs[0]);
  return (id) => open($(id));
}
