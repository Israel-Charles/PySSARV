// Keyboard and gamepad. Both give a throttle and a steering angle from -1 to 1.

const DRIVING = {
  KeyW: "forward", ArrowUp: "forward", KeyS: "back", ArrowDown: "back",
  KeyA: "left", ArrowLeft: "left", KeyD: "right", ArrowRight: "right",
};
const STICK_REST = 0.1, TRIGGER_REST = 0.05;
const DRIVER_KEY = "KeyH";
// Buttons of the browser's "standard" layout.
const B = 1, X = 2, Y = 3, LEFT_BUMPER = 4, RIGHT_BUMPER = 5, LEFT_TRIGGER = 6, RIGHT_TRIGGER = 7, START = 9;

export class Input {
  #held = new Set();
  #sent = { keyboard: false, gamepad: false };
  #pressed = new Set(); // on the gamepad, to do something once per press

  // `on` holds drive(source, throttle, steering, active, driver), stop(), release(), record(),
  // mark(), gamepad(text), and `keys`, a function per key code.
  constructor(on) {
    this.on = on;
    this.deadman = false; // the car only moves while something is held
    addEventListener("keydown", (event) => this.#keyDown(event));
    addEventListener("keyup", (event) => this.#held.delete(event.code));
    // Keys released while another window is in front are never reported.
    addEventListener("blur", () => this.#letGo());
    document.addEventListener("visibilitychange", () => document.hidden && this.#letGo());
    requestAnimationFrame(() => this.#tick());
  }

  #keyDown(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    const typing = target.matches?.("input:not([type=range]):not([type=checkbox]), select, dialog *");
    if (typing) return;
    if (event.code === "Space") {
      event.preventDefault(); // it would press the button that has the focus
      if (!event.repeat) this.on.stop();
      return;
    }
    if (event.code.startsWith("Arrow") && target.matches?.("input, [role=tab]")) return;
    if (event.code in DRIVING || (this.deadman && event.code === DRIVER_KEY)) {
      event.preventDefault();
      this.#held.add(event.code);
    } else if (!event.repeat) {
      this.on.keys[event.code]?.();
    }
  }

  // Repeats what is held, because the car stops when it hears nothing.
  #tick() {
    this.#send("keyboard", this.#keyboard());
    this.#send("gamepad", this.#gamepad());
    requestAnimationFrame(() => this.#tick());
  }

  #send(source, [throttle, steering, active, driver]) {
    const held = active || driver;
    if (held || this.#sent[source]) this.on.drive(source, throttle, steering, active, driver);
    this.#sent[source] = held;
  }

  #letGo() {
    this.#held.clear();
    for (const source in this.#sent) this.#send(source, [0, 0, false, false]);
  }

  #keyboard() {
    const driver = this.#held.has(DRIVER_KEY);
    const held = new Set([...this.#held].map((code) => DRIVING[code]).filter(Boolean));
    return [held.has("forward") - held.has("back"), held.has("left") - held.has("right"), held.size > 0, driver];
  }

  #gamepad() {
    const pads = [...(navigator.getGamepads?.() ?? [])].filter((pad) => pad?.connected);
    const pad = pads.find((one) => one.mapping === "standard");
    this.on.gamepad(describePads(pads, pad));
    if (!pad || !document.hasFocus()) return [0, 0, false, false];
    if (this.#once(pad, B)) this.on.stop();
    if (this.#once(pad, START) && this.deadman) this.on.release();
    if (this.#once(pad, Y)) this.on.record();
    if (this.#once(pad, X)) this.on.mark();
    const throttle = trigger(pad, RIGHT_TRIGGER) - trigger(pad, LEFT_TRIGGER);
    const stick = pad.axes[0] ?? 0;
    const steering = Math.abs(stick) < STICK_REST
      ? 0 : -Math.sign(stick) * (Math.abs(stick) - STICK_REST) / (1 - STICK_REST);
    if (this.deadman) return [throttle, steering, isPressed(pad, LEFT_BUMPER), isPressed(pad, RIGHT_BUMPER)];
    return [throttle, steering, throttle !== 0 || steering !== 0, false];
  }

  // Whether this button has just been pressed.
  #once(pad, button) {
    const before = this.#pressed.has(button), now = isPressed(pad, button);
    if (now) this.#pressed.add(button);
    else this.#pressed.delete(button);
    return now && !before;
  }
}

function isPressed(pad, button) {
  return pad.buttons[button]?.pressed ?? false;
}

function trigger(pad, button) {
  const value = pad.buttons[button]?.value ?? 0;
  return value < TRIGGER_REST ? 0 : value;
}

function describePads(pads, usable) {
  if (usable) return `Ready: ${usable.id.replace(/\s*\(.*$/, "")}`;
  if (pads.length) {
    return `${pads[0].id.replace(/\s*\(.*$/, "")}: this browser does not know its layout. `
      + "Move its X/D switch to the other side if it has one, or try Chrome.";
  }
  if (!isSecureContext) {
    return "None found. Most browsers only allow one on this computer or over a secure connection.";
  }
  return "None found. Press a button on it.";
}
