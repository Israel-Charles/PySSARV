// The map with its buttons and layers, for both pages.

import { MapView } from "./map.js";
import { $, make } from "./page.js";
import { showScales } from "./scales.js";

const TURN = Math.PI / 12;
const CAMERAS = { "first-person": "first", hood: "hood", chase: "chase" };

const isPressed = (id) => $(id).getAttribute("aria-pressed") === "true";

// `place(x, y, heading)` is called when someone has put the car somewhere.
export function openView(place = () => {}) {
  const view = new MapView($("map"), $("mini"), {
    view: ({ mode, carUp, angle }) => {
      $("follow").setAttribute("aria-pressed", mode === "follow");
      $("car-up").setAttribute("aria-pressed", carUp);
      for (const [id, camera] of Object.entries(CAMERAS)) $(id).setAttribute("aria-pressed", mode === camera);
      $("upright").hidden = angle === 0;
      $("upright").firstElementChild.style.rotate = `${-angle}rad`;
    },
    layers: () => showLayers(view),
    place,
  });
  const follow = () => view.look(view.mode === "follow" ? "free" : "follow");
  const carUp = () => view.carUp(!isPressed("car-up"));
  $("follow").addEventListener("click", follow);
  $("car-up").addEventListener("click", carUp);
  for (const [id, camera] of Object.entries(CAMERAS)) $(id).addEventListener("click", () => view.through(camera));
  $("turn-left").addEventListener("click", () => view.turn(TURN));
  $("turn-right").addEventListener("click", () => view.turn(-TURN));
  $("upright").addEventListener("click", () => view.upright());
  $("whole").addEventListener("click", () => view.showAll());
  $("zoom-in").addEventListener("click", () => view.zoom(1.4));
  $("zoom-out").addEventListener("click", () => view.zoom(1 / 1.4));
  showLayers(view);
  const keys = {
    KeyF: follow,
    KeyT: carUp,
    KeyV: () => view.nextCamera(),
    KeyQ: () => view.turn(TURN),
    KeyE: () => view.turn(-TURN),
  };
  return { view, keys };
}

function showLayers(view) {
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
