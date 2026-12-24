"use strict";

const form = document.getElementById("photo-form");
const gallery = document.getElementById("gallery");
const published = document.getElementById("published");
const cover = document.getElementById("cover");
const wallpaper = document.getElementById("wallpaper");
let changed = false;

function checkGallery() {
  for (const box of [published, cover]) {
    box.disabled = !gallery.value;
    if (!gallery.value) box.checked = false;
  }
  document.getElementById("needs-gallery").hidden = Boolean(gallery.value);
}
gallery.addEventListener("change", () => {
  cover.checked = false; // it was meant for the other gallery
  checkGallery();
  checkPublishing();
});
checkGallery();

// --- Preview picture and wallpaper: ask before another picture is replaced ---

function checkPublishing() {
  document.getElementById("needs-publishing").hidden = published.checked || !(cover.checked || wallpaper.checked);
}
published.addEventListener("change", checkPublishing);
cover.addEventListener("change", () => {
  const { dataset, text } = gallery.selectedOptions[0];
  if (cover.checked && dataset.cover) {
    cover.checked = confirm(`“${dataset.cover}” is the preview picture of “${text}”. Replace it with this photo?`);
  }
  checkPublishing();
});
wallpaper.addEventListener("change", () => {
  if (wallpaper.checked && wallpaper.dataset.current) {
    wallpaper.checked = confirm(`${wallpaper.dataset.current} is the wallpaper of the home page. Replace it with this photo?`);
  }
  checkPublishing();
});
checkPublishing();

// --- Crop: the white box shows the published part, see crop_box in images.py ---

const frame = document.getElementById("frame");
const box = document.getElementById("crop");
const ratio = document.getElementById("ratio");
const ratioInputs = [document.getElementById("ratio-width"), document.getElementById("ratio-height")];
const position = document.getElementById("crop-position");
const photoRatio = frame.dataset.width / frame.dataset.height;

// Width divided by height, or null for native and while a custom ratio is incomplete.
function chosenRatio() {
  if (!ratio.value) return null;
  const custom = ratio.value === "custom";
  if (custom && !ratioInputs.every((input) => input.value && input.checkValidity())) return null;
  const [across, down] = custom ? ratioInputs.map((input) => Number(input.value)) : ratio.value.split(":").map(Number);
  return across / down;
}

// Size of the box as a share of the photo; one side always fills it.
function cropSize() {
  const chosen = chosenRatio() ?? photoRatio;
  return { width: Math.min(1, chosen / photoRatio), height: Math.min(1, photoRatio / chosen) };
}

function showCrop() {
  const custom = ratio.value === "custom";
  document.getElementById("custom-ratio").hidden = !custom;
  for (const input of ratioInputs) {
    input.disabled = !custom;
    input.required = custom;
  }
  const { width, height } = cropSize();
  box.hidden = chosenRatio() === null;
  // Less than a thousandth is only rounding, as with 5472 × 3648 and 3:2.
  document.getElementById("position-label").hidden = box.hidden || Math.min(width, height) > 0.999;
  box.style.width = `${100 * width}%`;
  box.style.height = `${100 * height}%`;
  box.style.left = `${100 * (1 - width) * position.value}%`;
  box.style.top = `${100 * (1 - height) * position.value}%`;
}

ratio.addEventListener("change", () => {
  position.value = 0.5;
  showCrop();
});
for (const input of [...ratioInputs, position]) input.addEventListener("input", showCrop);
showCrop();

let drag = null;
box.addEventListener("pointerdown", (event) => {
  if (event.button !== 0) return;
  event.preventDefault();
  box.setPointerCapture(event.pointerId);
  drag = { x: event.clientX, y: event.clientY, start: Number(position.value) };
});
box.addEventListener("pointermove", (event) => {
  if (!drag) return;
  const { width, height } = cropSize();
  const way = (1 - width) * frame.clientWidth + (1 - height) * frame.clientHeight; // one of them is 0
  if (way < 1) return;
  const moved = width < 1 ? event.clientX - drag.x : event.clientY - drag.y;
  position.value = Math.min(1, Math.max(0, drag.start + moved / way));
  changed = true;
  showCrop();
});
for (const type of ["pointerup", "pointercancel"]) box.addEventListener(type, () => { drag = null; });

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
