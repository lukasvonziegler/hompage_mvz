"use strict";

const $ = (id) => document.getElementById(id);
const grid = $("grid");
const viewer = $("viewer");

const dateFormat = new Intl.DateTimeFormat("de-CH", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

let tags = [];
let photos = [];
let tagNames = new Map();
let selected = [];   // slugs of the active filter
let visible = [];    // photos matching the filter
let current = null;  // photo in the full view

// --- The address holds the whole state: ?tags=a,b&foto=key ---

function readAddress() {
  const query = new URLSearchParams(location.search);
  selected = [...new Set((query.get("tags") || "").split(","))].filter((slug) => tagNames.has(slug));
  visible = photos.filter((photo) => selected.every((slug) => photo.tags.includes(slug)));
  current = visible.find((photo) => photo.key === query.get("foto")) || null;
}

function address(slugs, photo) {
  const parts = [];
  if (slugs.length) parts.push(`tags=${slugs.join(",")}`);
  if (photo) parts.push(`foto=${photo.key}`);
  return parts.length ? `?${parts.join("&")}` : location.pathname;
}

function go(url, { replace = false, state = null } = {}) {
  history[replace ? "replaceState" : "pushState"](state, "", url);
  render();
}

// --- Overview ---

function dateText(photo) {
  return photo.date ? dateFormat.format(new Date(`${photo.date}T00:00:00Z`)) : "";
}

function tagText(photo) {
  return photo.tags.map((slug) => tagNames.get(slug)).join(", ");
}

function altText(photo) {
  return photo.title || tagText(photo) || "Foto";
}

function createImage(photo, sizes) {
  const image = new Image();
  image.alt = altText(photo);
  image.sizes = sizes;
  image.srcset = photo.images.map((entry) => `${entry.src} ${entry.width}w`).join(", ");
  return image;
}

function createTile(photo) {
  const link = document.createElement("a");
  const image = createImage(photo, "(max-width: 740px) 100vw, (max-width: 1150px) 50vw, 33vw");
  image.loading = "lazy";
  link.dataset.key = photo.key;
  link.append(image);
  link.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    go(address(selected, photo), { state: { opened: true } });
  });
  return link;
}

const tiles = new Map();
let shownFilter = null;

function renderOverview() {
  const filter = selected.join(",");
  if (filter === shownFilter) return;
  shownFilter = filter;

  grid.replaceChildren(...visible.map((photo) => {
    if (!tiles.has(photo.key)) tiles.set(photo.key, createTile(photo));
    const tile = tiles.get(photo.key);
    tile.href = address(selected, photo);
    return tile;
  }));

  $("status").textContent = photos.length === 0 ? "Hier gibt es noch keine Fotos."
    : visible.length === 0 ? "Keine Fotos mit diesen Schlagwörtern."
    : visible.length === 1 ? "1 Foto" : `${visible.length} Fotos`;

  $("filter").hidden = tags.length === 0;
  $("reset").setAttribute("aria-pressed", selected.length === 0);
  for (const button of $("filter").querySelectorAll("[data-slug]")) {
    const slug = button.dataset.slug;
    const active = selected.includes(slug);
    const count = visible.filter((photo) => photo.tags.includes(slug)).length;
    button.setAttribute("aria-pressed", active);
    button.disabled = count === 0 && !active;
    button.lastChild.textContent = count;
  }
}

function createFilter() {
  const reset = document.createElement("button");
  reset.type = "button";
  reset.id = "reset";
  reset.textContent = "Alle anzeigen";
  reset.addEventListener("click", () => { if (selected.length) go(address([], null)); });
  $("filter").append(reset, ...tags.map(({ slug, name }) => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.slug = slug;
    button.append(name, document.createElement("span"));
    button.addEventListener("click", () => {
      go(address(selected.includes(slug) ? selected.filter((other) => other !== slug) : [...selected, slug], null));
    });
    return button;
  }));
}

// --- Full view ---

let shownPhoto = null;

function renderViewer() {
  if (!current) {
    const last = shownPhoto;
    shownPhoto = null;
    if (viewer.open) viewer.close();
    $("stage").replaceChildren();
    if (last) tiles.get(last.key)?.focus({ preventScroll: false });
    return;
  }
  if (current !== shownPhoto) {
    shownPhoto = current;
    const image = createImage(current, viewerSizes(current));
    // The small version fills the space until the large one has loaded.
    image.style.backgroundImage = `url("${current.images[0].src}")`;
    $("stage").replaceChildren(image);
    $("title").textContent = current.title;
    $("description").textContent = current.description;
    $("details").textContent = [dateText(current), tagText(current)].filter(Boolean).join(" · ");
    const index = visible.indexOf(current);
    $("position").textContent = `${index + 1} / ${visible.length}`;
    $("previous").hidden = index === 0;
    $("next").hidden = index === visible.length - 1;
    for (const neighbour of [visible[index + 1], visible[index - 1]]) {
      if (neighbour) createImage(neighbour, viewerSizes(neighbour));
    }
  }
  if (!viewer.open) viewer.showModal();
}

function viewerSizes(photo) {
  return `min(100vw, ${Math.round(100 * photo.width / photo.height)}vh)`;
}

function step(offset) {
  const target = visible[visible.indexOf(current) + offset];
  if (target) go(address(selected, target), { replace: true, state: history.state });
}

function closeViewer() {
  if (!current) return;
  if (history.state?.opened) history.back();
  else go(address(selected, null), { replace: true });
}

$("close").addEventListener("click", closeViewer);
$("previous").addEventListener("click", () => step(-1));
$("next").addEventListener("click", () => step(1));
viewer.addEventListener("close", closeViewer); // Escape
document.addEventListener("keydown", (event) => {
  if (!current || event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.key === "ArrowLeft") step(-1);
  if (event.key === "ArrowRight") step(1);
});

let touch = null;
viewer.addEventListener("touchstart", (event) => {
  const zoomed = window.visualViewport && window.visualViewport.scale > 1.05;
  touch = event.touches.length === 1 && !zoomed ? event.touches[0] : null;
}, { passive: true });
viewer.addEventListener("touchend", (event) => {
  if (!touch) return;
  const x = event.changedTouches[0].clientX - touch.clientX;
  const y = event.changedTouches[0].clientY - touch.clientY;
  touch = null;
  if (Math.abs(x) > 50 && Math.abs(x) > 1.5 * Math.abs(y)) step(x < 0 ? 1 : -1);
});

// --- Start ---

function render() {
  readAddress();
  renderOverview();
  renderViewer();
}

async function start() {
  try {
    const response = await fetch("photos.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(response.status);
    ({ tags, photos } = await response.json());
  } catch {
    $("status").textContent = "Die Fotos konnten nicht geladen werden. Bitte lade die Seite neu.";
    return;
  }
  tags.sort((a, b) => a.name.localeCompare(b.name, "de"));
  tagNames = new Map(tags.map((tag) => [tag.slug, tag.name]));
  createFilter();
  window.addEventListener("popstate", render);
  render();
}

start();
