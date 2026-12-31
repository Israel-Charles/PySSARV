import { isClean, setClean } from "./layout.js";
import { Keys } from "./keys.js";
import { Link } from "./link.js";
import { $, duration, fixed, hint, make, megabytes, problem, startTabs, wordsOf } from "./page.js";
import { Player } from "./player.js";
import { showScales } from "./scales.js";
import { Timeline } from "./timeline.js";
import { openView } from "./view.js";

window.name = "pyssarv-runs";
const NOBODY = { none: "nobody", program: "a program", car_gamepad: "car's gamepad" };
const MARKS = { contact: "\u25bc", failed: "\u2715", mark: "\u2691", lap: "\u21bb", change: "\u2022" };

let setup = null;
let runs = [];
let chosen = null; // the file that is open, or that is being opened
let events = [];
let shownTrack = null;

const { view, keys: viewKeys } = openView();
const openTab = startTabs();
const timeline = new Timeline((time) => player.seek(time));
const player = new Player({
  fetch: async (number) => {
    const file = chosen;
    try {
      return await link.call("part", { file, number });
    } catch (error) {
      if (file === chosen) problem(error.message);
      throw error;
    }
  },
  show,
  changed: () => { $("play").textContent = player.playing ? "Pause" : "Play"; },
});

const link = new Link({
  state: (text) => {
    $("link-state").textContent = text;
    document.body.classList.toggle("offline", text !== "");
    if (isClean() || !text) hint(text);
  },
  refused: () => keys.ask(true),
  setup: begin,
  runs: ({ runs: found }) => {
    runs = found;
    showList();
    const wanted = new URLSearchParams(location.hash.slice(1)).get("run");
    if (!chosen && runs.length) open(runs.find((run) => run.file === wanted)?.file ?? runs[0].file);
    else if (chosen) showFacts();
  },
  progress: ({ file, share }) => { if (file === chosen) $("repeat-share").value = share; },
}, "runs-link");
const keys = new Keys(link);

function begin(message) {
  setup = message;
  keys.worked(message.shared);
  link.on.state("");
  $("car-name").textContent = message.name;
  $("to-drive").hidden = !message.driving;
  for (const control of document.querySelectorAll(".needs-control")) control.disabled = message.role !== "control";
  $("run-name").readOnly = $("run-note").readOnly = message.role !== "control";
}

async function ask(action, details) {
  try {
    return await link.call(action, details);
  } catch (error) {
    problem(error.message);
    return undefined;
  }
}

const infoOf = (file) => runs.find((run) => run.file === file);
const titleOf = (run) => run.name || [wordsOf(run.map), wordsOf(run.driver)].filter(Boolean).join(", ") || run.file;
const dateOf = (run) => (run.recorded ? new Date(run.recorded).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");

// The list

function showList() {
  const words = $("filter").value.toLowerCase().split(/\s+/).filter(Boolean);
  const by = $("sort").value;
  const found = runs.filter((run) => {
    const text = [titleOf(run), run.map, wordsOf(run.driver), run.note, run.kind, run.file].join(" ").toLowerCase();
    return words.every((word) => text.includes(word));
  });
  if (by === "seconds") found.sort((a, b) => b.seconds - a.seconds);
  else if (by !== "recorded") found.sort((a, b) => (by === "name" ? titleOf(a).localeCompare(titleOf(b)) : a[by].localeCompare(b[by])));
  $("runs").replaceChildren(...found.map(rowOf));
  $("none").hidden = found.length > 0;
  $("none").textContent = runs.length ? "None of them fits." : `Nothing is recorded in ${setup.folder} yet. Press Record on the page of the car, or start with: pyssarv sim --record`;
}

function rowOf(run) {
  const button = make("button", { type: "button", className: "run" },
    make("span", { className: "title" }, make("b", { textContent: titleOf(run) }), make("span", { textContent: run.problem ? "" : duration(run.seconds) })),
    make("small", { textContent: run.problem ? `Cannot be read: ${run.problem}` : [dateOf(run), run.map, run.name ? wordsOf(run.driver) : "", run.kind === "simulator" ? "" : run.kind].filter(Boolean).join(" \u00b7 ") }));
  if (run.growing) button.append(make("small", { className: "growing", textContent: "being recorded" }));
  if (run.file === chosen) button.setAttribute("aria-current", "true");
  button.addEventListener("click", () => open(run.file));
  return make("li", {}, button);
}

// One run

async function open(file, at = 0) {
  chosen = file;
  history.replaceState(null, "", `#run=${encodeURIComponent(file)}`);
  $("repeated").replaceChildren();
  $("repeating").hidden = true;
  $("run").hidden = false;
  $("no-run").hidden = true;
  showList();
  showFacts();
  player.pause();
  if (infoOf(file)?.problem) return;
  hint("Opening");
  const run = await ask("open", { file });
  if (file !== chosen) return;
  hint("");
  if (!run) return;
  run.file = file;
  events = eventsOf(run);
  showEvents();
  showSettings(run.settings);
  document.body.classList.toggle("has-telemetry", run.telemetry !== null);
  shownTrack = null;
  view.keep([...run.layers, "path", "contacts", "car", "lidar"]);
  drawPath(run);
  timeline.open(run, events);
  player.open(run, at);
  showFacts();
  if (run.state === null) hint("Where the car was is not recorded.");
}

function eventsOf(run) {
  const found = run.events.map(({ kind, time, text }) => ({ kind, time, text: kind === "mark" ? text || "Mark" : text }));
  if (run.state) {
    const { time, contacts, laps } = run.state;
    for (let i = 1; i < time.length; i++) {
      if (contacts[i] > contacts[i - 1]) found.push({ kind: "contact", time: time[i], text: "Touched a wall" });
      if (laps[i] > laps[i - 1]) found.push({ kind: "lap", time: time[i], text: `Lap ${laps[i]} done` });
    }
  }
  return found.sort((a, b) => a.time - b.time);
}

function drawPath({ state }) {
  const lines = [], touched = [];
  if (state) {
    const { x, y, contacts } = state, every = Math.max(1, Math.floor(x.length / 6000));
    let line = [];
    for (let i = 0; i < x.length; i += every) {
      if (line.length && Math.hypot(x[i] - line.at(-2), y[i] - line.at(-1)) > 1) { // the car was carried
        lines.push(line);
        line = [];
      }
      line.push(x[i], y[i]);
    }
    lines.push(line);
    for (let i = 1; i < x.length; i++) if (contacts[i] > contacts[i - 1]) touched.push(x[i], y[i]);
  }
  view.update({ layers: {
    path: lines.map((points) => ({ kind: "line", color: "car", size: 1.5, points })),
    contacts: [{ kind: "mark", color: "danger", size: 12, points: touched }],
  } });
}

function showFacts() {
  const run = infoOf(chosen);
  if (!run) { // it was deleted
    chosen = null;
    $("run").hidden = true;
    $("no-run").hidden = false;
    return;
  }
  for (const [id, value] of [["run-name", run.name], ["run-note", run.note]]) {
    if (document.activeElement !== $(id)) $(id).value = value;
  }
  $("run-problem").hidden = !run.problem && !run.unrepeatable;
  $("run-problem").textContent = run.problem ? `Cannot be read: ${run.problem}` : `Cannot be repeated: ${run.unrepeatable}.`;
  $("repeat").disabled = setup.role !== "control" || Boolean(run.problem || run.unrepeatable);
  $("reload").hidden = !(player.run?.file === run.file && run.seconds > player.run.seconds + 1);
  const facts = {
    Recorded: dateOf(run),
    Length: duration(run.seconds) + (run.done || run.growing ? "" : ", cut off"),
    Car: run.kind,
    Map: run.map,
    Path: player.run?.file === run.file && player.run.from_odometry ? "from the car's speed and turning, so it drifts" : "",
    "Driven by": wordsOf(run.driver),
    ...(run.growing ? {} : {
      Laps: run.laps,
      "Wall contacts": run.contacts,
      Distance: `${fixed(run.distance, 1)} m`,
      "Top speed": `${fixed(run.top_speed, 1)} m/s`,
      Marks: run.marks,
    }),
    "Not recorded": run.left_out.join(", "),
    File: `${run.file}, ${megabytes(run.size)}`,
    PySSARV: [run.version, run.commit].filter(Boolean).join(", "),
    Computer: `${run.system}. Python ${run.python}, NumPy ${run.numpy}, ${run.backend}`,
  };
  $("facts").replaceChildren(...Object.entries(facts).filter(([, value]) => value !== "")
    .map(([name, value]) => make("div", {}, make("dt", { textContent: name }), make("dd", { textContent: value }))));
}

function showEvents() {
  $("events").replaceChildren(...(events.length ? events.map((event) => {
    const button = make("button", { type: "button" },
      make("i", { className: event.kind, textContent: MARKS[event.kind] ?? "" }),
      make("span", { className: "when", textContent: `${fixed(event.time, 1)} s` }), make("span", { textContent: event.text }));
    button.addEventListener("click", () => jump(event.time));
    return make("li", {}, button);
  }) : [make("li", { className: "note", textContent: "Nothing special." })]));
}

function showSettings(settings) {
  $("settings").replaceChildren(...Object.entries(settings).map(([slot, { entry, params }]) => make("details", {},
    make("summary", {}, wordsOf(slot), make("small", { textContent: entry === slot ? "" : `  ${wordsOf(entry)}` })),
    make("dl", {}, ...Object.entries(params).map(([name, value]) => make("div", {}, make("dt", { textContent: wordsOf(name) }), make("dd", { textContent: value })))))));
}

// One moment

function show(moment) {
  const { time, car, state, layers, track, control, asked, telemetry, driver, doing, loaded } = moment;
  if (track && track !== shownTrack) {
    view.setTrack(track);
    if (shownTrack === null && view.mode === "free") view.showAll();
    shownTrack = track;
  }
  view.car = car;
  view.update({ state, layers });
  showScales($("readout"), view.layers);
  timeline.show(time);
  $("map").classList.toggle("loading", !loaded);
  const source = control?.source ?? "none";
  $("source").textContent = control?.held ? "held still" : source === "driver" ? wordsOf(driver) : NOBODY[source] ?? source;
  const words = [...(control?.helping ?? []).map((slot) => doing[slot]), ...(control?.showing ?? []).map((slot) => doing[slot] && `would be ${doing[slot]}`)];
  $("assisting").textContent = words.filter(Boolean).join(",\n") || "nothing";
  $("assisting").dataset.now = control?.helping.length ? "helping" : control?.showing.length ? "showing" : "";
  $("asked-speed").textContent = asked ? fixed(asked.speed, 2) : "?";
  $("car-speed").textContent = state ? fixed(state.speed, 1) : "?";
  const angle = ((state?.steering ?? 0) * 180) / Math.PI;
  $("steering").textContent = fixed(Math.abs(angle), 0);
  $("wheel").style.rotate = `${-angle}deg`;
  $("contacts").textContent = state?.contacts ?? "?";
  $("contacts").classList.toggle("touching", Boolean(state?.touching));
  $("laps").textContent = state?.laps ?? "?";
  if (telemetry) {
    $("current").textContent = `${fixed(telemetry.motor_current, 1)} A`;
    const full = telemetry.battery_charge >= 0 ? `, ${fixed(100 * telemetry.battery_charge, 0)}%` : "";
    $("battery").textContent = `${fixed(telemetry.battery_voltage, 1)} V${full}`;
  }
}

function jump(time) {
  player.pause();
  player.seek(time);
}

function nextEvent(way) {
  const found = way > 0 ? events.find((event) => event.time > player.time + 0.02) : events.findLast((event) => event.time < player.time - 0.02);
  if (found) jump(found.time);
}

function togglePlay() {
  if (player.playing) player.pause();
  else player.play();
}

// Changes

async function describe(details) {
  await ask("describe", { file: chosen, ...details });
}

async function repeat() {
  const file = chosen;
  $("repeated").replaceChildren();
  $("repeating").hidden = false;
  $("repeat-share").value = 0;
  $("repeat").disabled = true;
  try {
    const result = await link.call("repeat", { file });
    if (file === chosen) $("repeated").replaceChildren(...describeResult(result));
  } catch (error) {
    if (file === chosen) $("repeated").replaceChildren(make("p", { className: "failure", textContent: error.message }));
  }
  $("repeating").hidden = true;
  $("repeat").disabled = false;
}

function describeResult({ identical, values, different, first, driven, took, played_back: played, notes }) {
  const count = (number) => number.toLocaleString("en-US");
  const found = [make("p", { className: identical ? "identical" : "failure", textContent: identical
    ? `Identical. All ${count(values)} values came out the same.`
    : `${count(different)} of ${count(values)} values differ. The first: ${first}` })];
  found.push(make("p", { className: "note", textContent: `${duration(driven)} repeated in ${duration(took)}.` }));
  for (const [slot, why] of Object.entries(played)) found.push(make("p", { className: "note", textContent: `${wordsOf(slot)} was played back: ${why}.` }));
  for (const note of notes) found.push(make("p", { className: "note", textContent: `${note}.` }));
  return found;
}

$("filter").addEventListener("input", showList);
$("sort").addEventListener("change", showList);
$("run-name").addEventListener("change", () => describe({ name: $("run-name").value }));
$("run-note").addEventListener("change", () => describe({ note: $("run-note").value }));
$("run-name").addEventListener("keydown", (event) => { if (event.key === "Enter") $("run-name").blur(); });
$("repeat").addEventListener("click", repeat);
$("cancel-repeat").addEventListener("click", () => ask("cancel_repeat"));
$("reload").addEventListener("click", () => open(chosen, player.time));
$("delete").addEventListener("click", async () => {
  const run = infoOf(chosen);
  if (!confirm(`Delete "${titleOf(run)}" (${duration(run.seconds)}, ${dateOf(run)})? It cannot be brought back.`)) return;
  if (await ask("delete", { file: run.file }) !== undefined) {
    chosen = null;
    openTab("tab-list");
  }
});
$("play").addEventListener("click", togglePlay);
$("to-start").addEventListener("click", () => jump(0));
$("step-back").addEventListener("click", () => player.step(-1));
$("step-on").addEventListener("click", () => player.step(1));
$("next-event").addEventListener("click", () => nextEvent(1));
$("rate").addEventListener("change", () => {
  player.speed = Number($("rate").value);
  $("rate").blur();
});

const pressed = {
  ...viewKeys,
  KeyC: () => setClean(!isClean()),
  KeyN: (event) => nextEvent(event.shiftKey ? -1 : 1),
  Home: () => jump(0),
  End: () => jump(player.length),
  ArrowLeft: (event) => move(event, -1),
  ArrowRight: (event) => move(event, 1),
};

function move(event, way) {
  if (event.shiftKey) jump(player.time + way);
  else player.step(way);
}

addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.matches?.("input:not([type=range]):not([type=checkbox]), textarea, select, dialog *")) return;
  if (event.code === "Space") {
    event.preventDefault();
    if (!event.repeat) togglePlay();
    return;
  }
  if (event.code.startsWith("Arrow") && event.target.matches?.("[role=tab]")) return;
  if (!pressed[event.code]) return;
  event.preventDefault();
  pressed[event.code](event);
});

keys.start();
