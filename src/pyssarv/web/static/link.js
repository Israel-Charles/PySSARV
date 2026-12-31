// The connection to PySSARV: it comes back by itself after a break.

const TYPES = { f4: Float32Array, u1: Uint8Array, u2: Uint16Array, i2: Int16Array };
const REFUSED = 4401;

export class Link {
  #socket = null;
  #calls = new Map();
  #next = 1;
  #wait = 250;
  #retry = 0;
  #following = null; // the call whose answer is the next message

  // `on` holds a function per message type, plus `state(text)` and `refused()`.
  constructor(on, path = "link") {
    this.on = on;
    this.path = path;
    this.delay = null; // ms for a message to go there and back
    setInterval(() => this.#send({ type: "ping", sent: performance.now() }), 1000);
  }

  // Connect with this key, in place of the connection there may be.
  open(key) {
    this.key = key;
    clearTimeout(this.#retry);
    this.#drop();
    this.on.state("Connecting");
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${scheme}://${location.host}/${this.path}`);
    socket.binaryType = "arraybuffer";
    socket.onopen = () => socket.send(JSON.stringify({ key, name: pageName() }));
    socket.onmessage = (event) => { if (socket === this.#socket) this.#receive(unpack(event.data)); };
    socket.onclose = (event) => { if (socket === this.#socket) this.#closed(event); };
    this.#socket = socket;
  }

  // Ask for something to be done. Gives the answer, and rejects with the reason when it is refused.
  call(action, details = {}) {
    const id = this.#next++;
    if (!this.#send({ type: "call", id, do: action, with: details })) {
      return Promise.reject(new Error("not connected"));
    }
    return new Promise((resolve, reject) => this.#calls.set(id, { resolve, reject }));
  }

  drive(source, throttle, steering, active, driver) {
    this.#send({ type: "drive", source, throttle, steering, active, driver });
  }

  #send(message) {
    if (this.#socket?.readyState !== WebSocket.OPEN) return false;
    this.#socket.send(JSON.stringify(message));
    return true;
  }

  #receive(message) {
    this.#wait = 250;
    if (this.#following) {
      this.#following.resolve(message);
      this.#following = null;
    } else if (message.type === "pong") {
      this.delay = performance.now() - message.sent;
    } else if (message.type === "reply") {
      const call = this.#calls.get(message.id);
      this.#calls.delete(message.id);
      if (message.error) call?.reject(new Error(message.error));
      else if (message.follows) this.#following = call ?? { resolve() {} };
      else call?.resolve(message.result ?? null);
    } else {
      this.on[message.type]?.(message);
    }
  }

  #drop() {
    const old = this.#socket;
    this.#socket = null;
    this.delay = null;
    for (const call of this.#calls.values()) call.reject(new Error("the connection was lost"));
    this.#calls.clear();
    this.#following?.reject?.(new Error("the connection was lost"));
    this.#following = null;
    old?.close();
  }

  #closed(event) {
    this.#drop();
    if (event.code === REFUSED) {
      this.on.state("Key needed");
      this.on.refused();
      return;
    }
    this.on.state("Not connected, trying again");
    this.#retry = setTimeout(() => this.open(this.key), this.#wait);
    this.#wait = Math.min(this.#wait * 2, 4000);
  }
}

// The layout is described in wire.py.
function unpack(buffer) {
  const length = new DataView(buffer).getUint32(0, true);
  const { arrays, message } = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, length)));
  const start = 4 + length;
  const views = arrays.map(([offset, size, type]) => new TYPES[type](buffer, start + offset, size));
  return withArrays(message, views);
}

function withArrays(value, views) {
  if (value === null || typeof value !== "object") return value;
  if (Array.isArray(value)) return value.map((item) => withArrays(item, views));
  if ("array" in value) return views[value.array];
  for (const key in value) value[key] = withArrays(value[key], views);
  return value;
}

function pageName() {
  const system = /iPhone|iPad|Android|Windows|Mac|Linux/.exec(navigator.userAgent)?.[0] ?? "Browser";
  const browser = /Firefox|Edg|Chrome|Safari/.exec(navigator.userAgent)?.[0] ?? "";
  return `${browser.replace("Edg", "Edge")} on ${system}`.trim();
}
