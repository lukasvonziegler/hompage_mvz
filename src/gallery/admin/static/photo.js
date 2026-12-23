"use strict";

const form = document.getElementById("photo-form");
let changed = false;

form.addEventListener("input", () => { changed = true; });
form.addEventListener("submit", () => { changed = false; });
window.addEventListener("beforeunload", (event) => {
  if (changed) event.preventDefault();
});

document.addEventListener("keydown", (event) => {
  if (event.target.closest("input, textarea, select") || event.altKey || event.ctrlKey || event.metaKey) return;
  const id = { ArrowLeft: "before", ArrowRight: "after" }[event.key];
  document.getElementById(id)?.click();
});
