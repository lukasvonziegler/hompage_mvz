"use strict";

for (const select of document.querySelectorAll(".filters select")) {
  select.addEventListener("change", () => {
    const query = new URLSearchParams();
    for (const [name, value] of new FormData(select.form)) if (value) query.set(name, value);
    location.href = query.size ? `/?${query}` : "/";
  });
}

const grid = document.getElementById("grid");
if (grid) {
  const STORAGE = "gallery-selection";
  const tiles = [...grid.querySelectorAll(".tile")];
  const actions = document.querySelectorAll("[data-action]");
  const error = document.getElementById("error");
  const gallery = document.getElementById("gallery");
  let anchor = null;

  const isSelected = (tile) => tile.getAttribute("aria-pressed") === "true";
  const setSelected = (tile, on) => tile.setAttribute("aria-pressed", on);

  function update() {
    const count = tiles.filter(isSelected).length;
    document.getElementById("count").textContent = `${count} selected`;
    for (const button of actions) button.disabled = count === 0;
  }

  tiles.forEach((tile, index) => {
    tile.addEventListener("click", (event) => {
      const on = !isSelected(tile);
      if (event.shiftKey && anchor !== null) {
        const [from, to] = [Math.min(anchor, index), Math.max(anchor, index)];
        for (const other of tiles.slice(from, to + 1)) setSelected(other, true);
      } else {
        setSelected(tile, on);
      }
      anchor = index;
      update();
    });
    tile.addEventListener("dblclick", () => { location.href = tile.dataset.href; });
  });

  for (const [id, on] of [["all", true], ["none", false]]) {
    document.getElementById(id).addEventListener("click", () => {
      for (const tile of tiles) setSelected(tile, on);
      anchor = null;
      update();
    });
  }

  async function run(action) {
    const ids = tiles.filter(isSelected).map((tile) => Number(tile.dataset.id));
    if (!ids.length) return;
    if (action === "delete" && !confirm(`Delete ${ids.length} photo(s)? The originals go to library/trash, but titles and descriptions are lost.`)) return;
    error.textContent = "";
    for (const button of actions) button.disabled = true;
    try {
      await post("/photos/bulk", { ids, action, gallery: gallery?.value });
    } catch (problem) {
      error.textContent = problem.message;
      update();
      return;
    }
    // Keep the selection, so several actions can follow each other.
    sessionStorage.setItem(STORAGE, JSON.stringify(ids));
    location.reload();
  }

  for (const button of actions) {
    if (button.type === "submit") continue;
    button.addEventListener("click", () => run(button.dataset.action));
  }
  document.getElementById("gallery-form").addEventListener("submit", (event) => {
    event.preventDefault();
    run("move");
  });

  const remembered = new Set(JSON.parse(sessionStorage.getItem(STORAGE) || "[]"));
  sessionStorage.removeItem(STORAGE);
  for (const tile of tiles) if (remembered.has(Number(tile.dataset.id))) setSelected(tile, true);
  update();
}
