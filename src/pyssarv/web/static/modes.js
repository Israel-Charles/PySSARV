// Off, Show and On, side by side.

import { explain } from "./tips.js";

export class ModeButtons {
  #buttons;

  // `about` says what each mode does. `change(mode)` is called when one is pressed.
  constructor(label, about, change) {
    this.element = Object.assign(document.createElement("span"), { className: "joined", role: "group", ariaLabel: label });
    this.#buttons = new Map(Object.entries(about).map(([mode, help]) => {
      const button = Object.assign(document.createElement("button"), {
        type: "button", textContent: mode[0].toUpperCase() + mode.slice(1),
      });
      explain(button, help);
      button.addEventListener("click", () => {
        change(mode);
        button.blur(); // so that the keys drive again
      });
      return [mode, button];
    }));
    this.element.append(...this.#buttons.values());
  }

  show(current, mine) {
    for (const [mode, button] of this.#buttons) {
      button.setAttribute("aria-pressed", mode === current);
      button.disabled = !mine;
    }
  }
}
