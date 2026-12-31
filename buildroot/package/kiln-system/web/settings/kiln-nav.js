// SPDX-License-Identifier: GPL-3.0-or-later
// Kiln OS: a button in Fluidd's and Mainsail's side bar that opens the Kiln OS
// Settings page in a new tab (docs/settings-page.md). nginx puts this script
// into the interface's index.html as it sends it, so the interface's own files
// stay as released and its updates don't remove the button. The button is a
// copy of one of the interface's own, so it looks like them. If neither side
// bar is found (an interface changed its page), nothing is added.
(() => {
  "use strict";
  const PAGE = "/machine/kiln_os/settings/", NAME = "Kiln OS";
  const ICON = "M12 2A10 10 0 1 0 12 22A10 10 0 1 0 12 2ZM12 3.6A8.4 8.4 0 1 1 12 20.4A8.4 8.4 0 1 1 12 3.6Z" +
    "M10.68 17.6H7.49V6.4H10.68ZM13.88 11.39L16.5 17.6H13.08L10.76 11.63L13.19 6.4H16.26Z";
  let button = null;

  // The side bar's last entry (the part to copy) and where the copy goes
  function find() {
    const f = document.querySelector(".nav-items > a:last-of-type");   // Fluidd: Settings, the button above it
    if (f) return { entry: f, put: (b) => f.before(b) };
    const all = document.querySelectorAll(".v-navigation-drawer .nav-scrollbar a.small-list-item");
    const m = all[all.length - 1];                                     // Mainsail: at the end
    return m && { entry: m.parentElement, put: (b) => m.parentElement.after(b) };
  }

  function add() {
    if (button && button.isConnected) return;
    const at = find();
    if (!at) return;
    const copy = at.entry.cloneNode(true);      // without the interface's click handler
    const link = copy.matches("a") ? copy : copy.querySelector("a");
    const path = link.querySelector("svg path"), title = link.querySelector(".v-list-item__title");
    if (!path || !title) return;
    link.classList.remove("v-list-item--active", "v-item--active", "active-nav-item", "secondary--text");
    for (const a of ["id", "aria-current", "aria-describedby"]) link.removeAttribute(a);
    link.href = PAGE;
    link.target = "_blank";
    link.rel = "noopener";
    link.title = NAME;
    link.dataset.kiln = "settings";
    path.setAttribute("d", ICON);
    title.textContent = NAME;
    button = copy;
    at.put(copy);
  }

  // The side bar is drawn once the interface is connected, and again after a
  // lost connection
  new MutationObserver(add).observe(document.documentElement, { childList: true, subtree: true });
  add();
})();
