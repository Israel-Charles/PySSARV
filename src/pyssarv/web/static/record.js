// The controls for recording: when it runs, and what is left out.

import { $, duration, make, megabytes, notice, problem } from "./page.js";
import { explain } from "./tips.js";

const NAMES = {
  driving: "Driving", sensors: "Motor and sensors", lidar: "LiDAR", drawings: "Drawings", repeating: "For repeating",
};
const LOST = {
  driving: "Without it, watching and comparing lack what is missing.",
  sensors: "Without it, watching and comparing lack what is missing. A repeat needs what the driver and the assists read.",
  lidar: "Without it, a repeat of the simulator works the scans out again. A run of a real LiDAR cannot be repeated.",
  drawings: "Without it, the player does not show them. A repeat works them out again.",
  repeating: "Without it, a run can be watched and compared, but not repeated.",
};

export class RecordPanel {
  #groups = new Map(); // name: { element, box, size, topics }
  #left = new Set();
  #now = null;
  #problem = "";

  // `ask(action, details)` gives the answer, or nothing if it was refused. `leaveOut(text)` asks for
  // a change of that option.
  constructor(ask, leaveOut) {
    this.ask = ask;
    this.leaveOut = leaveOut;
    $("record").addEventListener("click", () => this.toggle());
    $("mark").addEventListener("click", () => this.mark());
    $("save-last").addEventListener("click", () => this.saveLast());
    $("mark-with").addEventListener("submit", (event) => {
      event.preventDefault();
      this.mark($("mark-text").value);
      $("mark-text").value = "";
    });
  }

  async toggle() {
    if (this.#now?.recording) {
      const file = await this.ask("end_recording");
      if (file) saved("Recorded. ", file);
    } else if (await this.ask("record", this.#named())) {
      this.#clearName();
    }
  }

  async saveLast() {
    const file = await this.ask("save_last", this.#named());
    if (!file) return;
    this.#clearName();
    saved("Saved. ", file);
  }

  async mark(text = "") {
    if (await this.ask("mark", { text }) !== undefined) notice(text ? `Marked: ${text}` : "Marked.");
  }

  // `now` is what the recorder says about itself.
  update(now, mine) {
    this.#now = now;
    const { recording, seconds, bytes, groups, unrepeatable, values } = now;
    document.body.classList.toggle("recording", recording);
    $("record").setAttribute("aria-pressed", recording);
    $("record-text").textContent = recording ? `${duration(seconds)}, ${megabytes(bytes)}` : "Record";
    explain($("record"), recording ? "End the recording (Y)" : "Record from now on (Y)");
    $("recording-clean").textContent = recording ? duration(seconds) : "";
    $("mark").hidden = !recording && !values.keep_last;
    const span = values.keep_last_for < 120 ? `${values.keep_last_for} s` : `${Number((values.keep_last_for / 60).toFixed(1))} min`;
    $("save-last").hidden = !values.keep_last;
    $("save-last").textContent = `Save last ${span}`;
    explain($("save-last"), `Write what just happened to a file. ${duration(now.kept)} are kept in memory, ${megabytes(now.kept_bytes)}`);
    $("recording-now").textContent = recording ? `Recording ${now.file}` : "Not recording.";
    $("unrepeatable").hidden = !unrepeatable;
    $("unrepeatable").textContent = `A run like this cannot be repeated: ${unrepeatable}.`;
    if (now.problem && now.problem !== this.#problem) problem(now.problem);
    this.#problem = now.problem;
    $("record-problem").hidden = !now.problem;
    $("record-problem").textContent = now.problem;
    this.#left = new Set(values.leave_out.split(/[\s,]+/).filter(Boolean));
    this.#showGroups(groups, mine);
  }

  #named() {
    return { name: $("record-name").value, note: $("record-note").value };
  }

  #clearName() {
    $("record-name").value = $("record-note").value = "";
  }

  #showGroups(groups, mine) {
    let total = 0, known = false;
    for (const group of groups) {
      let row = this.#groups.get(group.name);
      if (!row) {
        this.#groups.set(group.name, row = this.#group(group));
        $("record-groups").append(row.element);
      }
      show(row, group.on, group.rate, mine);
      for (const topic of group.topics) {
        let line = row.topics.get(topic.name);
        if (!line) {
          row.topics.set(topic.name, line = this.#topic(topic.name));
          row.list.append(line.element);
        }
        show(line, group.on && topic.on, topic.rate, mine && group.on);
        if (topic.problem) explain(line.name, topic.problem);
        if (group.on && topic.on && topic.rate !== null) total += topic.rate;
      }
      if (!group.topics.length && group.on && group.rate !== null) total += group.rate;
      known ||= group.rate !== null;
    }
    $("record-total").textContent = known ? `About ${megabytes(60 * total)} per minute like this.` : "";
  }

  #group({ name, about }) {
    const { box, size } = this.#switch(name);
    const title = make("b", { textContent: NAMES[name] ?? name });
    explain(title, `${about}. ${LOST[name] ?? ""}`);
    const list = make("ul");
    const head = make("summary", {}, box, " ", title, size);
    return { element: make("li", {}, make("details", {}, head, list)), box, size, list, name: title, topics: new Map() };
  }

  #topic(name) {
    const { box, size } = this.#switch(name);
    const label = make("span", { textContent: name });
    return { element: make("li", {}, make("label", {}, box, " ", label), size), box, size, name: label };
  }

  #switch(name) {
    const box = make("input", { type: "checkbox", ariaLabel: `Record ${name}` });
    box.addEventListener("change", () => {
      if (box.checked) this.#left.delete(name);
      else this.#left.add(name);
      this.leaveOut([...this.#left].join(", "));
      box.blur();
    });
    return { box, size: make("small", { className: "size" }) };
  }
}

function show({ element, box, size }, on, rate, mine) {
  if (document.activeElement !== box) box.checked = on;
  box.disabled = !mine;
  element.classList.toggle("left-out", !on);
  const text = rate === null ? "" : rate * 60 < 5000 ? "under 0.01 MB" : `${(rate * 60 / 1e6).toFixed(rate * 60 < 1e6 ? 2 : 1)} MB`;
  if (size.textContent !== text) size.textContent = text;
}

function saved(text, file) {
  notice(text, make("a", { href: `runs.html#run=${encodeURIComponent(file)}`, target: "pyssarv-runs", textContent: "Watch it" }));
}
