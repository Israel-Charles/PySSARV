// Help beside whatever the pointer or the keyboard is on. Any element with data-tip has it.

const DELAY_MS = 150;
const GAP = 6, EDGE = 8; // pixels

const box = Object.assign(document.createElement("div"), { id: "tip", hidden: true });
box.setAttribute("aria-hidden", "true"); // screen readers get aria-description instead
document.body.append(box);

let current = null; // what the pointer or the keyboard is on, even when its help is dismissed
let timer = 0;

// Give an element help, or change it.
export function explain(element, text) {
  if (element.dataset.tip === text) return;
  element.dataset.tip = text;
  element.setAttribute("aria-description", text);
  if (element === current && !box.hidden) showBeside(element);
}

export function showTip(text, x, y) {
  box.textContent = text;
  box.hidden = false;
  box.style.left = `${Math.max(EDGE, Math.min(x, innerWidth - box.offsetWidth - EDGE))}px`;
  box.style.top = `${y}px`;
}

export function hideTip() {
  current = null;
  dismiss();
}

function dismiss() {
  clearTimeout(timer);
  box.hidden = true;
}

function showBeside(element) {
  if (!element.isConnected) return hideTip();
  const place = element.getBoundingClientRect();
  showTip(element.dataset.tip, place.left, 0);
  const above = place.top - box.offsetHeight - GAP;
  box.style.top = `${above >= EDGE ? above : place.bottom + GAP}px`;
}

function point(element) {
  if (element === current) return;
  hideTip();
  if (!element) return;
  current = element;
  timer = setTimeout(() => showBeside(element), DELAY_MS);
}

for (const element of document.querySelectorAll("[data-tip]")) {
  element.setAttribute("aria-description", element.dataset.tip);
}
document.addEventListener("pointerover", (event) => point(event.target.closest("[data-tip]")));
document.documentElement.addEventListener("pointerleave", (event) => {
  // A finger that lifts leaves too, and the help should stay to be read.
  if (event.pointerType !== "touch") hideTip();
});
document.addEventListener("focusin", (event) => {
  if (event.target.matches(":focus-visible")) point(event.target.closest("[data-tip]"));
});
document.addEventListener("focusout", (event) => {
  if (current && event.target.closest("[data-tip]") === current) hideTip();
});
document.addEventListener("pointerdown", (event) => {
  if (event.target.closest("button, select, input")) dismiss();
});
document.addEventListener("keydown", (event) => { if (event.key === "Escape") dismiss(); });
document.addEventListener("scroll", hideTip, true);
