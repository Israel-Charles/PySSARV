// The switch for the driver, its method, and its main settings.

import { ModeButtons } from "./modes.js";
import { ParamControls } from "./params.js";
import { explain } from "./tips.js";

const SLOT = "driver";
const MAIN = ["side", "distance", "never_past_middle", "speed", "slow_in_bends", "slow_at_walls"]; // those a method has. The rest is under Tune
const MODES = {
  off: "Does nothing",
  show: "Draws what it sees, but leaves the car alone",
  on: "Drives when nobody else does",
};

export class DriverPanel {
  #methods = document.createElement("select");
  #fields = document.createElement("fieldset");
  #params = document.createElement("div");
  #note = Object.assign(document.createElement("p"), { className: "failure", hidden: true });
  #modes;
  #controls = null;
  #entry = "";
  #mode = "off";

  // `tune(slot, param, value)` and `choose(slot, entry)` ask for a change.
  constructor(parent, tune, choose) {
    this.parent = parent;
    this.tune = tune;
    this.#modes = new ModeButtons("Driver", MODES, (mode) => tune(SLOT, "mode", mode));
    this.#methods.addEventListener("change", () => {
      choose(SLOT, this.#methods.value);
      this.#methods.blur();
    });
    const method = Object.assign(document.createElement("div"), { className: "param" });
    this.#methods.id = "method";
    method.append(Object.assign(document.createElement("label"), { htmlFor: "method", textContent: "method" }), this.#methods);
    const title = Object.assign(document.createElement("b"), { textContent: "Drive by itself" });
    explain(title, "G switches it off and on");
    const head = Object.assign(document.createElement("div"), { className: "head" });
    head.append(title, this.#modes.element);
    this.#fields.append(method, this.#params);
    parent.append(head, this.#note, this.#fields);
  }

  // Off and on by key.
  toggle() {
    this.tune(SLOT, "mode", this.#mode === "on" ? "off" : "on");
  }

  get isOn() {
    return this.#mode === "on";
  }

  // `entries` describes the settings of each method.
  update(status, entries, mine) {
    const { entry, values } = status.slots[SLOT];
    if (entry !== this.#entry) {
      this.#entry = entry;
      this.#methods.replaceChildren(...Object.keys(entries).map((name) => new Option(wordsOf(name), name)));
      this.#methods.value = entry;
      explain(this.#methods.labels[0], entries[entry].about);
      const infos = MAIN.map((name) => entries[entry].params.find((info) => info.name === name)).filter(Boolean);
      this.#controls = new ParamControls(this.#params, infos, (param, value) => this.tune(SLOT, param, value));
    }
    this.#mode = values.mode;
    this.#modes.show(values.mode, mine);
    this.#controls.show(Object.fromEntries(Object.entries(values).filter(([name]) => MAIN.includes(name))));
    this.#fields.disabled = !mine;
    const failed = status.modules.some((module) => module.slot === SLOT && module.state === "failed");
    this.#note.hidden = !failed;
    this.#note.textContent = failed ? "Stopped after an error. See Tune, driver." : "";
  }

  // What the page says when `source` drives.
  nameOf(source) {
    const names = { none: "nobody", program: "a program", car_gamepad: "car's gamepad", [SLOT]: wordsOf(this.#entry) };
    return names[source] ?? source;
  }
}

function wordsOf(entry) {
  return entry.replaceAll("_", " ");
}
