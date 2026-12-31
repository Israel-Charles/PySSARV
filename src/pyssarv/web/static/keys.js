// The key that opens a shared car. It comes in the fragment of the link, which browsers do not send
// to servers or keep in logs. It is kept once it has worked.

import { $, make } from "./page.js";

const kept = () => localStorage.getItem("key") ?? "";
const keyIn = (text) => new URLSearchParams(text.slice(text.indexOf("#") + 1)).get("key");

export class Keys {
  #typed = make("input", { autocomplete: "off", autocapitalize: "off", spellcheck: false, required: true });
  #refused = make("p", { className: "failure", role: "alert", hidden: true, textContent: "That key was not accepted." });
  #cancel = make("button", { type: "submit", value: "cancel", formNoValidate: true, textContent: "Cancel" });
  #forget = make("button", { type: "submit", value: "forget", formNoValidate: true, textContent: "Forget the kept key" });
  #dialog;

  // `link` is what to open with the key.
  constructor(link) {
    this.link = link;
    this.#dialog = make("dialog", {}, make("form", { method: "dialog" },
      make("h2", { textContent: "Key for this car" }),
      this.#refused,
      make("p", { textContent: "Paste a key, or a whole link as shown where PySSARV was started. This browser keeps it for next time." }),
      make("label", {}, "Key ", this.#typed),
      make("div", { className: "row" },
        make("button", { type: "submit", value: "open", textContent: "Open" }), this.#cancel, this.#forget)));
    document.body.append(this.#dialog);
    this.#dialog.addEventListener("close", () => this.#answered());
    $("change-key").addEventListener("click", () => this.ask(false));
    // A new link opened in this tab only changes the fragment, and the page stays.
    addEventListener("hashchange", () => {
      const given = this.#fromAddress();
      if (given) link.open(given);
    });
  }

  start() {
    this.link.open(this.#fromAddress() ?? kept());
  }

  // The key was accepted. Only a shared car has one.
  worked(shared) {
    if (shared) localStorage.setItem("key", this.link.key);
    $("change-key").hidden = !shared;
  }

  ask(refused) {
    if (refused && this.link.key === kept()) localStorage.removeItem("key");
    this.#refused.hidden = !refused || !this.link.key;
    this.#cancel.hidden = refused && !kept();
    this.#forget.hidden = !kept();
    $("change-key").hidden = false;
    this.#typed.value = "";
    this.#dialog.returnValue = "";
    if (!this.#dialog.open) this.#dialog.showModal();
  }

  #answered() {
    const typed = this.#typed.value.trim(), choice = this.#dialog.returnValue;
    if (choice === "open" && typed) {
      this.link.open(keyIn(typed) ?? typed);
    } else if (choice === "forget") {
      localStorage.removeItem("key");
      this.link.open("");
    } else if (this.link.key !== kept() && kept()) {
      this.link.open(kept()); // back to the one that worked
    }
  }

  #fromAddress() {
    const given = keyIn(location.hash);
    if (given) history.replaceState(null, "", location.pathname);
    return given;
  }
}
