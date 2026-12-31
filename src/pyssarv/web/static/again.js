// Tries a moment of a run again: what is to be different, and how far it goes.

import { $, duration, fixed, make, wordsOf } from "./page.js";
import { ParamControls } from "./params.js";

const FIRST = ["driver", "steer_assist", "brake_assist", "recovery"]; // of the list of modules
const REAL_ONES = new Set(["10", "30", "end"]); // lengths that work on a real car

export class AgainPanel {
  #file = ""; // the run that is tried again
  #title = "of what happened";
  #choices = null; // of that run
  #at = 0;
  #mine = {}; // what is different: slot: { entry, params }, with an empty entry if it is the same
  #cards = new Map();
  #allowed = false;
  #asked = 0;
  #follows = true; // the moment is that of the player

  // `ask(action, details)` talks to the server. `start(file, details)` tries it again.
  constructor({ ask, start }) {
    this.ask = ask;
    $("again-start").addEventListener("click", () => start(this.#file, this.#details()));
    $("again-undo").addEventListener("click", () => this.#undo());
    $("again-people").addEventListener("change", () => this.#show());
  }

  allow(allowed) {
    this.#allowed = allowed;
    this.#show();
  }

  // A run that tried another one again leads to the same moment there, with the same changes.
  async open(run, at) {
    const again = Boolean(run.before?.file), file = again ? run.before.file : run.file;
    const asked = ++this.#asked;
    if (file !== this.#file) this.#choices = null;
    const choices = this.#choices ?? await this.ask("choices", { file });
    const now = again && choices ? await this.ask("choices", { file: run.file }) : null;
    if (asked !== this.#asked) return;
    this.#file = file;
    this.#choices = choices ?? null;
    $("again").hidden = !this.#choices;
    if (!this.#choices) return;
    this.#title = again ? "of what happened" : "of this run";
    this.#at = again ? run.info.tried_from : at;
    this.#follows = !again;
    this.#mine = now ? this.#differences(now.start) : {};
    if (again) $("again-people").value = run.info.alone ? "alone" : "same";
    for (const option of $("again-long").options) option.hidden = choices.decides_only && !REAL_ONES.has(option.value);
    if ($("again-long").selectedOptions[0]?.hidden) $("again-long").value = "end";
    $("again-about").textContent = choices.decides_only
      ? "The driver, the assists and the odometry decide again, with what the car measured then. It shows what the car would have been told. Where that leads is only known for the next moment, since from another place the LiDAR would have seen something else."
      : "Everything runs again from this moment on, also the car, the walls and the LiDAR.";
    this.#cards.clear();
    this.#show();
  }

  close() {
    this.#asked++;
    this.#file = "";
    this.#choices = null;
    $("again").hidden = true;
  }

  // The player is somewhere else.
  seek(time) {
    if (!this.#choices || !this.#follows || time === this.#at) return;
    const before = this.#changesUntil(this.#at);
    this.#at = time;
    if (this.#changesUntil(time) !== before) this.#show();
    else this.#showMoment();
  }

  #changesUntil(time) {
    return this.#choices.changes.filter((one) => one.time <= time).length;
  }

  // How each module was set at this moment.
  #then() {
    const now = { ...this.#choices.start };
    for (const { slot, entry, params } of this.#choices.changes.slice(0, this.#changesUntil(this.#at))) now[slot] = { entry, params };
    return now;
  }

  // The values that a module has without changes, if it is this entry.
  #usual(slot, entry) {
    const then = this.#then()[slot];
    if (entry === then.entry) return then.params;
    const { params, shared } = this.#choices.slots[slot][entry];
    return Object.fromEntries(params.map(({ name, value }) => [name, shared.includes(name) && name in then.params ? then.params[name] : value]));
  }

  #differences(now) {
    const then = this.#then(), found = {};
    for (const slot of Object.keys(this.#choices.slots)) {
      const { entry, params } = now[slot] ?? {};
      if (!entry || !this.#choices.slots[slot][entry]) continue;
      const usual = this.#usual(slot, entry);
      const other = Object.fromEntries(Object.entries(params).filter(([name, value]) => usual[name] !== value));
      if (entry !== then[slot].entry || Object.keys(other).length) found[slot] = { entry: entry === then[slot].entry ? "" : entry, params: other };
    }
    return found;
  }

  #details() {
    const long = $("again-long").value;
    // Another entry begins with the values that are saved for it, so all of them are sent.
    const others = Object.entries(this.#mine).map(([slot, { entry, params }]) => [slot, { entry, params: entry ? { ...this.#usual(slot, entry), ...params } : params }]);
    return {
      at: this.#at,
      others: Object.fromEntries(others),
      alone: $("again-people").value === "alone",
      laps: long.startsWith("laps") ? Number(long.slice(4)) : 0,
      seconds: /^\d+$/.test(long) ? Number(long) : null,
    };
  }

  #tune(slot, name, value) {
    const mine = this.#mine[slot] ??= { entry: "", params: {} };
    const entry = mine.entry || this.#then()[slot].entry;
    if (value === this.#usual(slot, entry)[name]) delete mine.params[name];
    else mine.params[name] = value;
    this.#tidy(slot);
  }

  #choose(slot, entry) {
    this.#mine[slot] = { entry: entry === this.#then()[slot].entry ? "" : entry, params: {} };
    this.#tidy(slot);
  }

  #undo(slot = null) {
    for (const one of slot ? [slot] : Object.keys(this.#mine)) {
      delete this.#mine[one];
      this.#cards.get(one).entry = null; // built again, since a field that was just used stays as it is
    }
    this.#show();
  }

  #tidy(slot) {
    const { entry, params } = this.#mine[slot];
    if (!entry && !Object.keys(params).length) delete this.#mine[slot];
    this.#show();
  }

  // What is shown

  #showMoment() {
    $("again-from").textContent = `${fixed(this.#at, 2)} s`;
    $("again-of").textContent = this.#title;
  }

  #show() {
    if (!this.#choices) return;
    this.#showMoment();
    const then = this.#then(), changes = [];
    const names = Object.keys(this.#choices.slots).sort((a, b) => rank(a) - rank(b));
    for (const slot of names) {
      if (!then[slot]) continue;
      const mine = this.#mine[slot], entry = mine?.entry || then[slot].entry;
      if (!this.#choices.slots[slot][entry]) continue;
      const usual = this.#usual(slot, entry), values = { ...usual, ...mine?.params };
      let card = this.#cards.get(slot);
      if (card?.entry !== entry) this.#cards.set(slot, card = this.#card(slot, entry, card?.element.open ?? slot === "driver"));
      card.controls.show(values);
      card.fields.disabled = !this.#allowed;
      for (const [i, info] of card.infos.entries()) card.params.children[i].classList.toggle("changed", usual[info.name] !== values[info.name]);
      if (!mine) continue;
      const words = Object.entries(mine.params).map(([name, value]) => (mine.entry ? `${wordsOf(name)} ${wordOf(value)}` : `${wordsOf(name)} ${wordOf(usual[name])} \u2192 ${wordOf(value)}`));
      changes.push([slot, [mine.entry && wordsOf(mine.entry), ...words].filter(Boolean).join(", ")]);
    }
    const wanted = names.map((slot) => this.#cards.get(slot)?.element).filter(Boolean), list = $("again-slots");
    if (wanted.length !== list.children.length || wanted.some((one, i) => one !== list.children[i])) list.replaceChildren(...wanted);
    $("again-changes").replaceChildren(...(changes.length ? changes.map(([slot, text]) => {
      const undo = make("button", { type: "button", textContent: "Undo", ariaLabel: `Undo ${wordsOf(slot)}`, disabled: !this.#allowed });
      undo.addEventListener("click", () => this.#undo(slot));
      return make("li", {}, make("span", {}, make("b", { textContent: wordsOf(slot) }), ` ${text}`), undo);
    }) : [make("li", { className: "note", textContent: "None yet. Without any, it comes out as it was recorded." })]));
    $("again-undo").hidden = changes.length < 2;
    const alone = $("again-people").value === "alone", mode = this.#mine.driver?.params.mode ?? then.driver?.params.mode;
    $("again-note").textContent = alone && mode !== "on" && !("mode" in (this.#mine.driver?.params ?? {})) ? "The driver was off then. It will be switched on."
      : alone && mode !== "on" ? "The driver does not drive with this mode, so the car stands."
      : !alone && mode !== "on" ? "The driver was off then, so other settings of it change nothing. Let it drive alone, or switch it on."
      : "";
    $("again-start").disabled = !this.#allowed;
  }

  #card(slot, entry, open) {
    const entries = this.#choices.slots[slot], infos = entries[entry].params;
    const params = make("div", { className: "params" }), fields = make("fieldset");
    const controls = new ParamControls(params, infos, (name, value) => this.#tune(slot, name, value));
    if (Object.keys(entries).length > 1) {
      const choose = make("select");
      choose.append(...Object.keys(entries).map((name) => new Option(wordsOf(name), name)));
      choose.value = entry;
      choose.addEventListener("change", () => this.#choose(slot, choose.value));
      fields.append(make("label", { className: "row" }, slot === "physics" ? "Model " : "Method ", choose));
    }
    fields.append(make("p", { className: "note", textContent: entries[entry].about }), params);
    const element = make("details", { open }, make("summary", { textContent: wordsOf(slot) }), fields);
    return { entry, element, controls, fields, params, infos };
  }
}

function rank(slot) {
  const at = FIRST.indexOf(slot);
  return at < 0 ? FIRST.length : at;
}

function wordOf(value) {
  return typeof value === "number" ? String(Number(value.toPrecision(6))) : typeof value === "boolean" ? (value ? "on" : "off") : value || "nothing";
}

// The part of "This run" that puts it beside what happened.
export function showCompared(run, openThen) {
  const { before, info } = run;
  $("compared").hidden = !info.origin;
  if (!info.origin) return;
  const back = make("button", { type: "button", textContent: "Open what happened" });
  back.addEventListener("click", openThen);
  $("compared-from").textContent = `From ${fixed(info.tried_from, 2)} s on, with other settings:`;
  $("compared-changes").replaceChildren(...(info.changes.length ? info.changes : ["Nothing was changed."]).map((textContent) => make("li", { textContent })));
  $("compared-back").replaceChildren(...(before.file ? [back] : [make("p", { className: "note", textContent: `What happened cannot be shown: ${before.problem}.` })]));
  const rows = before.rows ?? [];
  $("compared-table").hidden = !rows.length;
  $("compared-rows").replaceChildren(...rows.map(({ name, unit, before: then, now, digits }) => make("tr", {},
    make("th", { scope: "row", textContent: unit ? `${name}, ${unit}` : name }),
    ...[then, now].map((value) => make("td", { textContent: fixed(value, digits) })))));
  $("compared-time").textContent = rows.length ? `Both during the same ${duration(before.seconds)}.` : "";
}
