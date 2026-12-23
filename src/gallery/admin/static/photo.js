"use strict";

const form = document.getElementById("photo-form");
const gallery = document.getElementById("gallery");
const published = document.getElementById("published");
let changed = false;

function checkGallery() {
  published.disabled = !gallery.value;
  if (!gallery.value) published.checked = false;
  document.getElementById("needs-gallery").hidden = Boolean(gallery.value);
}
gallery.addEventListener("change", checkGallery);
checkGallery();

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
