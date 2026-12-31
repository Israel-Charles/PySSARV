// What is shown around the map, and dark or light. The choices are kept in this browser.

import { isDark, setTheme } from "./color.js";
import { $ } from "./page.js";
import { explain } from "./tips.js";

const kept = read();

for (const button of document.querySelectorAll("[data-shows]")) {
  const panel = $(button.dataset.shows);
  const show = (shown) => {
    panel.hidden = !shown;
    button.setAttribute("aria-pressed", shown);
  };
  show(kept[button.id] ?? true);
  button.addEventListener("click", () => {
    show(panel.hidden);
    keep(button.id, !panel.hidden);
  });
}

if (kept.theme) setTheme(kept.theme);
const nameTheme = () => explain($("theme"), isDark() ? "Switch to light" : "Switch to dark");
nameTheme();
$("theme").addEventListener("click", () => {
  const theme = isDark() ? "light" : "dark";
  setTheme(theme);
  keep("theme", theme);
  nameTheme();
});

export function isClean() {
  return document.body.classList.contains("clean");
}

export function setClean(clean) {
  document.body.classList.toggle("clean", clean);
  keep("clean", clean);
}
setClean(kept.clean ?? false);
$("clean").addEventListener("click", () => setClean(true));
$("leave-clean").addEventListener("click", () => setClean(false));

// Some browsers, such as those on iPhones, do not allow it.
$("full-screen").hidden = !document.fullscreenEnabled;
$("full-screen").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => {});
});
document.addEventListener("fullscreenchange", () => {
  const full = document.fullscreenElement !== null;
  $("full-screen").setAttribute("aria-pressed", full);
  explain($("full-screen"), full ? "Leave full screen" : "Full screen");
});

function read() {
  try {
    return JSON.parse(localStorage.getItem("layout")) ?? {};
  } catch {
    return {};
  }
}

function keep(name, value) {
  kept[name] = value;
  localStorage.setItem("layout", JSON.stringify(kept));
}
