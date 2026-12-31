import { AssistPanel } from "./assists.js";
import { DriverPanel } from "./driver.js";
import { Input } from "./input.js";
import { isClean, setClean } from "./layout.js";
import { Link } from "./link.js";
import { MapView } from "./map.js";
import { ParamControls } from "./params.js";
import { showScales } from "./scales.js";
import { explain } from "./tips.js";
import { TimingTable, TopicTable, fixed } from "./timing.js";

const $ = (id) => document.getElementById(id);
const make = (tag, properties = {}, ...children) => {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...children);
  return element;
};

const TURN = Math.PI / 12;
const CAMERA_BUTTONS = { "first-person": "first", hood: "hood", chase: "chase" };
const stops = document.querySelectorAll(".stop");

let setup = null;
let status = null;
let held = false;
let placing = false;
const cards = new Map();

const view = new MapView($("map"), $("mini"), {
  view: ({ mode, carUp, angle }) => {
    $("follow").setAttribute("aria-pressed", mode === "follow");
    $("car-up").setAttribute("aria-pressed", carUp);
    for (const [id, camera] of Object.entries(CAMERA_BUTTONS)) $(id).setAttribute("aria-pressed", mode === camera);
    $("upright").hidden = angle === 0;
    $("upright").firstElementChild.style.rotate = `${-angle}rad`;
  },
  layers: showLayers,
  place: (x, y, heading) => {
    setPlacing(false);
    ask("place", { x, y, heading });
  },
});
const timing = new TimingTable($("timing-rows"));
const topics = new TopicTable($("topic-rows"));
const assists = new AssistPanel($("assists"), $("assisting"), (...change) => tune(...change));
const driver = new DriverPanel($("driver"), (...change) => tune(...change), (slot, entry) => ask("switch", { slot, entry }));

const link = new Link({
  state: (text) => {
    $("link-state").textContent = text;
    document.body.classList.toggle("offline", text !== "");
    if (isClean() || !text) hint(text); // the header is hidden then
  },
  refused: () => askKey(true),
  setup: begin,
  track: (track) => view.setTrack(track),
  frame: showFrame,
  status: showStatus,
});

const input = new Input({
  drive: (source, throttle, steering, active, driver) => {
    if (inControl()) link.drive(source, throttle, steering, active, driver);
    else if (active || driver) hint("Someone else is in control. Press Take control to drive.");
  },
  stop: () => ask("hold", { held: true }),
  release: () => ask("hold", { held: false }),
  gamepad: (text) => { if ($("gamepad").textContent !== text) $("gamepad").textContent = text; },
  keys: {
    KeyG: () => driver.toggle(),
    KeyB: () => assists.toggle("brake_assist"),
    KeyL: () => assists.toggle("steer_assist"),
    KeyX: () => assists.toggle("recovery"),
    KeyR: () => { if (!setup?.deadman) ask("reset"); },
    KeyP: togglePause,
    KeyF: () => toggleFollow(),
    KeyT: () => view.carUp(!isPressed("car-up")),
    KeyV: () => view.nextCamera(),
    KeyQ: () => view.turn(TURN),
    KeyE: () => view.turn(-TURN),
    KeyC: () => setClean(!isClean()),
    Escape: () => setPlacing(false),
  },
});

// Asking for things

async function ask(action, details) {
  try {
    await link.call(action, details);
    return true;
  } catch (error) {
    problem(error.message);
    return false;
  }
}

function inControl() {
  return setup !== null && status?.driver === setup.you;
}

function isPressed(id) {
  return $(id).getAttribute("aria-pressed") === "true";
}

function toggleFollow() {
  view.look(view.mode === "follow" ? "free" : "follow");
}

function togglePause() {
  ask("speed", { value: status?.speed === 0 ? Number($("speed").value) : 0 });
}

function setPlacing(on) {
  placing = on;
  $("place").setAttribute("aria-pressed", on);
  view.startPlacing(on);
  hint(on ? "Press where the car goes, and drag to where it faces. Esc cancels." : "");
}

// Showing what comes in

function begin(message) {
  setup = message;
  if (message.shared) localStorage.setItem("key", link.key);
  $("change-key").hidden = !message.shared;
  link.on.state("");
  $("car-name").textContent = message.name;
  for (const part of ["wheels", "LiDAR"]) document.body.classList.toggle(`real-${part}`, message.real.includes(part));
  document.body.classList.toggle("deadman", message.deadman);
  document.body.classList.toggle("reads-gamepad", "car_gamepad" in message.families);
  input.deadman = message.deadman;
  $("kind").textContent = message.real.length ? `real ${message.real.join(" and ")}` : "simulation";
  document.title = `${message.name} - PySSARV`;
  explain($("page-rate"), `PySSARV ${message.version}`);
  cards.clear();
  $("panel-tune").replaceChildren();
  trackOptions = new ParamControls($("track-options"), message.track_options, () => {});
}

let trackOptions = null;
let countedAt = performance.now();

function showFrame(frame) {
  view.update(frame);
  $("clock").textContent = `${fixed(frame.now, 1)} s`;
  held = frame.control?.held ?? false;
  for (const stop of stops) {
    stop.textContent = held ? "Release" : "Stop";
    stop.classList.toggle("held", held);
  }
  const source = frame.control?.source ?? "none";
  $("source").textContent = held ? "held still" : driver.nameOf(source);
  assists.show(frame.control, frame.doing, frame.unable);
  $("asked-speed").textContent = fixed(frame.asked, 2);
  partHint = "";
  if (frame.gamepad) showCarGamepad(frame.gamepad);
  if (frame.lidar) showLidar(frame.lidar);
  if (frame.wheels) showWheels(frame.wheels);
  if (!partHint && setup.deadman) partHint = whatToHold(source);
  const state = frame.state;
  if (!state) return;
  $("car-speed").textContent = fixed(state.speed, 1);
  $("slip").textContent = fixed(Math.abs(state.side_speed), 1);
  const angle = (state.steering * 180) / Math.PI;
  $("steering").textContent = fixed(Math.abs(angle), 0);
  $("wheel").style.rotate = `${-angle}deg`;
  $("contacts").textContent = state.contacts;
  $("laps").textContent = state.laps;
  $("contacts").classList.toggle("touching", state.touching);
}

let partHint = ""; // about the real parts

function showWheels(wheels) {
  $("wheel-speed").textContent = wheels.ready ? `${fixed(wheels.speed ?? 0, 2)} m/s` : "?";
  $("current").textContent = wheels.ready ? `${fixed(wheels.current ?? 0, 1)} A` : "?";
  $("battery").textContent = wheels.ready ? battery(wheels) : "?";
  if (wheels.problem) partHint = `VESC: ${wheels.problem}`;
  else if (held && !setup.deadman) partHint = "The wheels are held. Press Release, and real wheels turn.";
}

function battery({ battery: volts, charge }) {
  const share = charge === null ? "" : `, ${fixed(100 * charge, 0)}%`;
  return `${fixed(volts ?? 0, 1)} V${share}`;
}

function showCarGamepad({ ready, name, problem, pressed }) {
  const held = pressed?.by_hand ? "by hand" : pressed?.driver ? "driver" : "nothing held";
  $("car-gamepad").textContent = !ready ? "none" : problem ? "let go of it" : held;
  explain($("car-gamepad"), [name, problem].filter(Boolean).join(": "));
}

function whatToHold(source) {
  if (held) return "The car is held. Press Release here, or Start on the gamepad. Then real wheels turn while a button is held.";
  if (source !== "none") return "";
  const driving = driver.isOn ? "Hold H or the right bumper to let the driver drive." : "The driver is off, G switches it on.";
  return `Hold W A S D or the left bumper to drive by hand. ${driving}`;
}

function showLidar({ ready, problem, seen }) {
  const meters = (far) => (seen ? (far === null ? "nothing" : `${fixed(far, 2)} m`) : "?");
  $("scans").textContent = ready ? `${fixed(topics.rate("scan"), 0)} per second` : "?";
  $("hits").textContent = seen ? `${fixed(100 * seen.hits, 0)}%` : "?";
  for (const way of ["ahead", "left", "right", "nearest"]) $(way).textContent = meters(seen?.[way]);
  const side = seen?.nearest_at > 0 ? "left" : "right";
  $("nearest-at").textContent = seen ? `${fixed(Math.abs(seen.nearest_at), 0)}\u00b0 ${side}` : "?";
  if (problem) partHint = `LiDAR: ${problem}. To find out why, stop this and run: pyssarv check lidar`;
}

function showStatus(message) {
  status = message;
  const mine = inControl(), person = status.visitors.find((one) => one.id === status.driver);
  document.body.classList.toggle("watching", !mine);
  for (const control of document.querySelectorAll(".needs-control")) control.disabled = !mine;
  $("take-control").hidden = mine || setup.role !== "control";
  for (const stop of stops) stop.disabled = setup.role !== "control" || (held && !mine);
  view.car = status.slots.car_specs.values;
  showScales($("readout"), view.layers);
  $("who").textContent = mine ? "You are in control" : person ? `${person.name} is in control` : "Nobody is in control";
  if (mine && !placing) hint(partHint);

  const frozen = status.speed === 0;
  $("pause").textContent = frozen ? "Resume" : "Pause";
  if (!frozen && document.activeElement !== $("speed")) $("speed").value = String(status.speed);
  timing.update(status);
  topics.update(status);
  $("timeline-length").textContent = 1000 * status.timeline_s;
  countFrames();
  $("backend").textContent = `Heavy math runs on ${status.backend}.`;

  for (const [name, slot] of Object.entries(status.slots)) showSlot(name, slot);
  driver.update(status, setup.families.driver, mine);
  assists.update(status, setup.families, mine);
  for (const module of status.modules) showFailure(module);
  showMaps();
  $("visitors").replaceChildren(...status.visitors.map((one) => make("li", {},
    `${one.name}${one.id === setup.you ? " (this page)" : ""}`,
    make("small", { textContent: one.id === status.driver ? " in control" : one.role === "watch" ? " can only watch" : "" }))));
}

function countFrames() {
  const passed = (performance.now() - countedAt) / 1000;
  if (passed < 1) return;
  const delay = link.delay === null ? "" : `, ${fixed(link.delay, 0)} ms there and back`;
  $("page-rate").textContent = `This page: ${fixed(view.drawn / passed, 0)} frames per second${delay}.`;
  view.drawn = 0;
  countedAt = performance.now();
}

let shownMaps = "";

function showMaps() {
  $("map-name").textContent = status.map;
  const wanted = status.maps.join("\n");
  if (wanted !== shownMaps || !$("maps").options.length) {
    const chosen = $("maps").value || status.map;
    $("maps").replaceChildren(...status.maps.map((name) => new Option(name)));
    $("maps").value = status.maps.includes(chosen) ? chosen : status.maps[0] ?? "";
    shownMaps = wanted;
  }
  if (!status.maps.length) $("load-map").disabled = true;
}

function showLayers() {
  $("layers").replaceChildren(...[...view.layers].map(([name, layer]) => {
    const box = make("input", { type: "checkbox", checked: layer.shown });
    box.addEventListener("change", () => {
      layer.shown = box.checked;
      view.redraw();
      showScales($("readout"), view.layers);
    });
    return make("li", {}, make("label", {}, box, ` ${view.label(name)}`));
  }));
}

// A card per module, rebuilt when another entry takes its place

function showSlot(name, slot) {
  let card = cards.get(name);
  if (card?.entry !== slot.entry) {
    const fresh = buildCard(name, slot);
    if (card) card.element.replaceWith(fresh.element);
    else $("panel-tune").append(fresh.element);
    cards.set(name, card = fresh);
    card.element.open = card.element.open || name === "physics";
  }
  card.controls.show(slot.values);
  card.fields.disabled = !inControl();
  const presets = slot.presets.join("\n");
  if (presets !== card.shownPresets) {
    card.presets.replaceChildren(new Option("Saved values", ""), ...slot.presets.map((one) => new Option(one)));
    card.shownPresets = presets;
  }
}

function buildCard(name, slot) {
  const entries = setup.families[slot.family];
  const about = make("p", { className: "note", textContent: entries[slot.entry].about });
  const params = make("div", { className: "params" });
  const controls = new ParamControls(params, entries[slot.entry].params, (param, value) => tune(name, param, value));
  const fields = make("fieldset");
  if (Object.keys(entries).length > 1) {
    const choose = make("select");
    choose.append(...Object.keys(entries).map((entry) => new Option(entry.replaceAll("_", " "), entry)));
    choose.value = slot.entry;
    choose.addEventListener("change", () => {
      ask("switch", { slot: name, entry: choose.value });
      choose.blur();
    });
    fields.append(make("label", { className: "row" }, slot.family === "physics" ? "Model " : "Method ", choose));
  }
  const failure = make("p", { className: "failure", hidden: true });
  const restart = make("button", { type: "button", textContent: "Restart" });
  restart.addEventListener("click", () => ask("switch", { slot: name, entry: slot.entry }));
  const presets = make("select", { ariaLabel: `Values to load for ${name}` });
  const load = make("button", { type: "button", textContent: "Load" });
  load.addEventListener("click", () => ask("load", { slot: name, preset: presets.value || null }));
  const save = make("button", { type: "button", textContent: "Save" });
  explain(save, "Write these values to the config folder");
  save.addEventListener("click", () => ask("save", { slot: name }));
  const saveAs = make("button", { type: "button", textContent: "Save as preset" });
  saveAs.addEventListener("click", () => {
    const preset = prompt(`Name for this set of ${name} values`);
    if (preset) ask("save", { slot: name, preset });
  });
  fields.append(about, params, make("div", { className: "row" }, save, saveAs), make("div", { className: "row" }, presets, load));
  const element = make("details", {}, make("summary", { textContent: name }), make("div", { className: "failure-row" }, failure), fields);
  const was = cards.get(name);
  if (was) element.open = was.element.open;
  return { entry: slot.entry, element, controls, fields, presets, failure, restart, shownPresets: null };
}

// Sliders move faster than changes need to be sent.
const waiting = new Map();

function tune(slot, param, value) {
  if (!waiting.has(slot)) {
    waiting.set(slot, {});
    setTimeout(() => {
      const values = waiting.get(slot);
      waiting.delete(slot);
      ask("tune", { slot, values });
    }, 40);
  }
  waiting.get(slot)[param] = value;
}

function showFailure(module) {
  const card = cards.get(module.slot);
  if (!card) return;
  const failed = module.state === "failed";
  if (failed === !card.failure.hidden && !failed) return;
  card.failure.hidden = !failed;
  card.failure.textContent = failed ? `Stopped after an error. ${module.error}` : "";
  if (failed) card.failure.after(card.restart);
  else card.restart.remove();
  if (failed) card.element.open = true;
}

// Messages over the map

function hint(text) {
  $("hint").textContent = text;
  $("hint").hidden = !text;
}

function problem(text) {
  const note = make("p", { textContent: text });
  $("problems").append(note);
  setTimeout(() => note.remove(), 5000);
}

// Buttons

$("take-control").addEventListener("click", () => ask("take_control"));
for (const stop of stops) stop.addEventListener("click", () => ask("hold", { held: !held }));
$("pause").addEventListener("click", togglePause);
$("speed").addEventListener("change", () => {
  ask("speed", { value: Number($("speed").value) });
  $("speed").blur();
});
$("follow").addEventListener("click", toggleFollow);
$("car-up").addEventListener("click", () => view.carUp(!isPressed("car-up")));
for (const [id, camera] of Object.entries(CAMERA_BUTTONS)) $(id).addEventListener("click", () => view.through(camera));
$("turn-left").addEventListener("click", () => view.turn(TURN));
$("turn-right").addEventListener("click", () => view.turn(-TURN));
$("upright").addEventListener("click", () => view.upright());
$("whole").addEventListener("click", () => view.showAll());
$("zoom-in").addEventListener("click", () => view.zoom(1.4));
$("zoom-out").addEventListener("click", () => view.zoom(1 / 1.4));
$("load-map").addEventListener("click", () => ask("load_map", { name: $("maps").value }));
$("reset").addEventListener("click", () => ask("reset"));
$("start-here").addEventListener("click", () => ask("start_here"));
$("place").addEventListener("click", () => setPlacing(!placing));
$("generate").addEventListener("submit", (event) => {
  event.preventDefault();
  generate();
});
$("track-name").addEventListener("input", ({ target }) => {
  target.setCustomValidity(target.validity.patternMismatch ? "Use letters, digits, _ and -, starting with a letter or digit." : "");
});
$("next-seed").addEventListener("click", () => {
  trackOptions.show({ seed: trackOptions.values().seed + 1 });
  generate();
});

async function generate() {
  const options = trackOptions.values();
  const saveAs = $("track-name").value.trim() || null;
  if (await ask("generate_map", { options, save_as: saveAs })) $("track-name").value = "";
}

const tabs = [...document.querySelectorAll("[role=tab]")];
const openTab = (tab) => {
  for (const one of tabs) {
    one.setAttribute("aria-selected", one === tab);
    one.tabIndex = one === tab ? 0 : -1;
    $(one.getAttribute("aria-controls")).hidden = one !== tab;
  }
};
for (const [i, tab] of tabs.entries()) {
  tab.addEventListener("click", () => openTab(tab));
  tab.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    const next = tabs[(i + step + tabs.length) % tabs.length];
    openTab(next);
    next.focus();
  });
}

// The key comes in the link's fragment, which browsers do not send to servers or keep in logs.
// It is kept once it has worked.

const keptKey = () => localStorage.getItem("key") ?? "";
const keyIn = (text) => new URLSearchParams(text.slice(text.indexOf("#") + 1)).get("key");

function askKey(refused) {
  if (refused && link.key === keptKey()) localStorage.removeItem("key");
  $("key-refused").hidden = !refused || !link.key;
  $("keep-key").hidden = refused && !keptKey();
  $("forget-key").hidden = !keptKey();
  $("change-key").hidden = false;
  $("key").value = "";
  $("ask-key").returnValue = "";
  if (!$("ask-key").open) $("ask-key").showModal();
}

$("change-key").addEventListener("click", () => askKey(false));
$("ask-key").addEventListener("close", () => {
  const typed = $("key").value.trim(), choice = $("ask-key").returnValue;
  if (choice === "open" && typed) {
    link.open(keyIn(typed) ?? typed);
  } else if (choice === "forget") {
    localStorage.removeItem("key");
    link.open("");
  } else if (link.key !== keptKey() && keptKey()) {
    link.open(keptKey()); // back to the one that worked
  }
});

// A new link opened in this tab only changes the fragment, and the page stays.
function openFromAddress() {
  const given = keyIn(location.hash);
  if (given) history.replaceState(null, "", location.pathname);
  return given;
}
addEventListener("hashchange", () => {
  const given = openFromAddress();
  if (given) link.open(given);
});

showLayers();
openTab(tabs[0]);
link.open(openFromAddress() ?? keptKey());
