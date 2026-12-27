// The switches for the assists, and what they are doing.

import { ParamControls } from "./params.js";
import { explain } from "./tips.js";

const NAMES = {
  brake_assist: { title: "Braking", key: "B" },
};
const MODES = {
  off: "Does nothing",
  show: "Draws what it would do, but leaves the car alone",
  on: "Helps whoever drives",
};
const SHOWN_MS = 400; // at least, so that a short moment can be seen
const WORDS_MS = 150; // at least, so that the words do not flicker

export class AssistPanel {
  #rows = new Map(); // slot: { element, buttons, state, strength, entry }
  #active = new Map(); // slot: { how, words, since, until }

  // `reading` shows what they do. `tune(slot, param, value)` asks for a change.
  constructor(list, reading, tune) {
    this.list = list;
    this.reading = reading;
    this.tune = tune;
  }

  // Off and on by key.
  toggle(slot) {
    const row = this.#rows.get(slot);
    if (row) this.tune(slot, "mode", row.mode === "on" ? "off" : "on");
  }

  // `families` describes the settings of every slot in `status`.
  update(status, families, mine) {
    const slots = status.topics.filter(({ type, writer }) => type === "Advice" && writer in status.slots)
      .map(({ writer }) => writer)
      .sort((a, b) => status.slots[b].values.priority - status.slots[a].values.priority);
    for (const name of slots) {
      const slot = status.slots[name];
      let row = this.#rows.get(name);
      if (row?.entry !== slot.entry) this.#rows.set(name, row = this.#row(name, slot, families[slot.family][slot.entry].params));
      row.mode = slot.values.mode;
      row.failed = status.modules.some((module) => module.slot === name && module.state === "failed");
      for (const [mode, button] of row.buttons) {
        button.setAttribute("aria-pressed", mode === row.mode);
        button.disabled = !mine;
      }
      row.fields.disabled = !mine;
      row.strength.show({ strength: slot.values.strength });
    }
    const wanted = slots.map((name) => this.#rows.get(name).element);
    if (wanted.some((element, i) => element !== this.list.children[i])) this.list.replaceChildren(...wanted);
  }

  // Which ones act now, from the newest frame. `doing` has a few words for each.
  show(control, doing) {
    const now = performance.now();
    for (const how of ["showing", "helping"]) {
      for (const slot of control?.[how] ?? []) {
        const words = how === "helping" ? doing[slot] : `would be ${doing[slot]}`, last = this.#active.get(slot);
        const keep = last?.how === how && (last.words === words || now - last.since < WORDS_MS);
        this.#active.set(slot, { ...(keep ? last : { how, words, since: now }), until: now + SHOWN_MS });
      }
    }
    for (const [slot, { until }] of this.#active) if (until < now) this.#active.delete(slot);
    const words = [];
    let most = "";
    for (const [slot, row] of this.#rows) {
      const active = row.mode === "off" ? null : this.#active.get(slot);
      const how = row.failed ? "failed" : active?.how ?? "";
      row.element.dataset.now = how;
      if (how) words.push(row.failed ? `${titleOf(slot).toLowerCase()} failed` : active.words);
      if (how && most !== "failed" && most !== "helping") most = how;
    }
    const ready = [...this.#rows.values()].filter((row) => row.mode !== "off").length;
    const text = words.length ? words.join(", ") : ready ? "ready" : "off";
    if (this.reading.textContent !== text) this.reading.textContent = text;
    this.reading.dataset.now = most;
  }

  #row(name, slot, infos) {
    const element = document.createElement("li");
    const title = Object.assign(document.createElement("b"), { textContent: titleOf(name) });
    const key = NAMES[name]?.key;
    if (key) explain(title, `${key} switches it off and on`);
    const group = Object.assign(document.createElement("span"), { className: "joined", role: "group", ariaLabel: titleOf(name) });
    const buttons = new Map(Object.entries(MODES).map(([mode, about]) => {
      const button = Object.assign(document.createElement("button"), {
        type: "button", textContent: mode[0].toUpperCase() + mode.slice(1),
      });
      explain(button, about);
      button.addEventListener("click", () => {
        this.tune(name, "mode", mode);
        button.blur(); // so that the keys drive again
      });
      return [mode, button];
    }));
    group.append(...buttons.values());
    const head = Object.assign(document.createElement("div"), { className: "head" });
    head.append(title, group);
    const fields = document.createElement("fieldset"), params = document.createElement("div");
    fields.append(params);
    const strength = new ParamControls(params, infos.filter((info) => info.name === "strength"),
      (param, value) => this.tune(name, param, value));
    element.append(head, fields);
    return { element, buttons, fields, strength, entry: slot.entry, mode: slot.values.mode, failed: false };
  }
}

function titleOf(slot) {
  const plain = slot.replaceAll("_", " ");
  return NAMES[slot]?.title ?? plain[0].toUpperCase() + plain.slice(1);
}
