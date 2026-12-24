"use strict";

const $ = (id) => document.getElementById(id);
const grid = $("grid");
const viewer = $("viewer");
const listTitle = document.title;

const dateFormat = new Intl.DateTimeFormat("de-CH", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

let galleries = [];
let photos = [];
let gallery = null;  // open gallery, or null for the list
let visible = [];    // photos of the open gallery
let current = null;  // photo in the full view

// --- The address holds the whole state: ?galerie=slug&foto=key ---

function photosOf(entry) {
  return photos.filter((photo) => photo.gallery === entry.slug);
}

function readAddress() {
  const query = new URLSearchParams(location.search);
  gallery = galleries.find((entry) => entry.slug === query.get("galerie")) || null;
  visible = gallery ? photosOf(gallery) : [];
  current = visible.find((photo) => photo.key === query.get("foto")) || null;
}

function address(entry, photo) {
  if (!entry) return location.pathname;
  return `?galerie=${entry.slug}${photo ? `&foto=${photo.key}` : ""}`;
}

function go(url, { replace = false, state = null } = {}) {
  closeInfo();
  history[replace ? "replaceState" : "pushState"](state, "", url);
  render();
}

// --- Overview ---

function dateText(photo) {
  return photo.date ? dateFormat.format(new Date(`${photo.date}T00:00:00Z`)) : "";
}

function altText(photo) {
  return photo.title || galleries.find((entry) => entry.slug === photo.gallery)?.name || "Foto";
}

// Pairs of label and value; unknown values are left out.
function exposure(photo) {
  return [
    ["Belichtungszeit", photo.exposure_time],
    ["Blende", photo.aperture],
    ["ISO", photo.iso],
    ["Brennweite", photo.focal_length],
  ].filter(([, value]) => value);
}

// --- Info button on a thumbnail: opens by mouse-over, tap or keyboard ---

let openInfo = null;

function closeInfo() {
  if (!openInfo) return;
  openInfo.classList.remove("open");
  openInfo.firstChild.setAttribute("aria-expanded", "false");
  openInfo = null;
}

function showInfo(info) {
  if (openInfo === info) return;
  closeInfo();
  openInfo = info;
  info.classList.add("open");
  info.firstChild.setAttribute("aria-expanded", "true");
}

// Lines are pairs of class name and text; empty ones are left out.
function addInfo(tile, subject, lines) {
  const filled = lines.filter(([, text]) => text);
  if (!filled.length) return;
  const info = document.createElement("div");
  info.className = "info";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "i";
  button.setAttribute("aria-label", `Informationen zu ${subject}`);
  button.setAttribute("aria-expanded", "false");
  const panel = document.createElement("div");
  panel.className = "panel";
  panel.append(...filled.map(([name, text]) => {
    const line = document.createElement("p");
    line.className = name;
    line.textContent = text;
    return line;
  }));
  info.append(button, panel);

  let pointer = "";
  info.addEventListener("pointerenter", (event) => { if (event.pointerType === "mouse") showInfo(info); });
  info.addEventListener("pointerleave", (event) => { if (event.pointerType === "mouse" && openInfo === info) closeInfo(); });
  button.addEventListener("pointerdown", (event) => { pointer = event.pointerType; });
  button.addEventListener("click", (event) => {
    // The mouse has opened it already; a tap or the keyboard (detail 0) toggles.
    if (openInfo === info && (event.detail === 0 || pointer !== "mouse")) closeInfo();
    else showInfo(info);
  });
  info.addEventListener("focusout", (event) => {
    if (openInfo === info && event.relatedTarget && !info.contains(event.relatedTarget)) closeInfo();
  });
  tile.append(info);
}

document.addEventListener("pointerdown", (event) => { if (openInfo && !openInfo.contains(event.target)) closeInfo(); });
document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeInfo(); });

function countText(count) {
  return count === 1 ? "1 Foto" : `${count} Fotos`;
}

// Leaves clicks that open a new tab or window to the browser.
function onPlainClick(link, action) {
  link.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    action();
  });
}

function createImage(photo, sizes) {
  const image = new Image();
  image.alt = altText(photo);
  image.sizes = sizes;
  image.srcset = photo.images.map((entry) => `${entry.src} ${entry.width}w`).join(", ");
  return image;
}

// A thumbnail appears softly once it has loaded.
function createThumbnail(photo, sizes) {
  const image = createImage(photo, sizes);
  image.loading = "lazy";
  image.classList.add("loading");
  for (const type of ["load", "error"]) image.addEventListener(type, () => image.classList.remove("loading"));
  return image;
}

function createTile(photo) {
  const tile = document.createElement("div");
  tile.className = "tile";
  const link = document.createElement("a");
  const image = createThumbnail(photo, "100vw"); // placeTiles sets the real size
  link.href = address(gallery, photo);
  link.append(image);
  onPlainClick(link, () => go(address(gallery, photo), { state: { opened: true } }));
  tile.append(link);
  addInfo(tile, altText(photo), [
    ["title", photo.title],
    ["text", photo.description],
    ["detail", dateText(photo)],
    ["detail", photo.camera && `Kamera: ${photo.camera}`],
    ["detail", photo.lens && `Objektiv: ${photo.lens}`],
    // On one line and without labels, as the panel of a small tile is low.
    ["detail", exposure(photo).map(([label, value]) => (label === "ISO" ? `ISO ${value}` : value)).join(" · ")],
  ]);
  return tile;
}

// Same condition as in the style sheet.
const phone = matchMedia("(max-width: 45rem)");
let placedWidth = 0;

// Gives each tile of the open gallery its place, see layout.js.
function placeTiles() {
  placedWidth = grid.clientWidth;
  if (!gallery || !placedWidth) return;
  const style = getComputedStyle(grid);
  const { height, tiles: places } = arrangePhotos(visible.map((photo) => photo.width / photo.height), {
    width: placedWidth,
    columnGap: parseFloat(style.columnGap),
    rowGap: parseFloat(style.rowGap),
    phone: phone.matches,
  });
  grid.style.height = `${height}px`;
  [...tiles.values()].forEach((tile, index) => {
    const place = places[index];
    tile.style.left = `${place.x}px`;
    tile.style.top = `${place.y}px`;
    tile.style.width = `${place.width}px`;
    tile.style.height = `${place.height}px`;
    // Tells the browser which image file to load.
    tile.querySelector("img").sizes = `${Math.ceil(100 * place.width / innerWidth)}vw`;
  });
}

new ResizeObserver(() => { if (grid.clientWidth !== placedWidth) placeTiles(); }).observe(grid);

function coverOf(entry) {
  const own = photosOf(entry);
  return own.find((photo) => photo.key === entry.cover) || own[0]; // or the newest
}

// Two galleries side by side, the large cover changing sides.
function createSpread(entries, index) {
  const spread = document.createElement("div");
  spread.className = "spread";
  const ratios = entries.map((entry) => coverOf(entry).width / coverOf(entry).height);
  const turned = index % 2 === 1;
  const shares = turned && entries.length === 2 ? coverShares(ratios[1], ratios[0]).reverse() : coverShares(...ratios);
  spread.classList.toggle("turned", turned);
  spread.append(...entries.map((entry, i) => createCard(entry, ratios[i], shares[i])));
  return spread;
}

function createCard(entry, ratio, share) {
  const tile = document.createElement("div");
  tile.className = "tile";
  tile.style.setProperty("--ratio", ratio);
  tile.style.setProperty("--share", share);
  const link = document.createElement("a");
  const image = createThumbnail(coverOf(entry), `(max-width: 45rem) 90vw, ${Math.ceil(90 * share)}vw`);
  image.alt = "";
  const name = document.createElement("h2");
  name.textContent = entry.name;
  const count = document.createElement("p");
  count.textContent = countText(photosOf(entry).length);
  link.href = address(entry, null);
  link.append(image, name, count);
  onPlainClick(link, () => openPage(address(entry, null)));
  tile.append(link);
  addInfo(tile, entry.name, [["text", entry.description]]);
  return tile;
}

function openPage(url) {
  go(url);
  scrollTo(0, 0);
  $("heading").focus({ preventScroll: true });
}

const tiles = new Map(); // of the open gallery
let shownGallery;        // undefined until the first rendering

function renderOverview() {
  if (gallery === shownGallery) return;
  shownGallery = gallery;
  tiles.clear();
  visible.forEach((photo) => tiles.set(photo.key, createTile(photo)));
  grid.replaceChildren(...tiles.values());
  grid.hidden = !gallery;
  $("galleries").hidden = Boolean(gallery);
  placeTiles();
  $("back").hidden = !gallery;
  $("tab").setAttribute("aria-current", gallery ? "true" : "page");
  $("heading").textContent = gallery ? gallery.name : "Galerien";
  $("lead").textContent = gallery ? gallery.description : "";
  $("lead").hidden = !gallery?.description;
  document.title = gallery ? `${gallery.name} – ${listTitle}` : listTitle;
  $("status").textContent = gallery ? countText(visible.length)
    : galleries.length === 0 ? "Hier gibt es noch keine Galerien."
    : galleries.length === 1 ? "1 Galerie" : `${galleries.length} Galerien`;
}

// --- Full view ---

let shownPhoto = null;

function renderViewer() {
  if (!current) {
    const last = shownPhoto;
    shownPhoto = null;
    if (viewer.open) viewer.close();
    $("stage").replaceChildren();
    if (last) tiles.get(last.key)?.querySelector("a").focus({ preventScroll: false });
    return;
  }
  if (current !== shownPhoto) {
    shownPhoto = current;
    const image = createImage(current, viewerSizes(current));
    // The small version fills the space until the large one has loaded.
    image.style.backgroundImage = `url("${current.images[0].src}")`;
    showOnStage(image);
    $("title").textContent = current.title;
    $("description").textContent = current.description;
    const details = [
      dateText(current), current.camera, current.lens,
      ...exposure(current).map(([label, value]) => `${label} ${value}`),
    ];
    $("details").replaceChildren(...details.filter(Boolean).map((text) => {
      const part = document.createElement("span");
      part.textContent = text;
      return part;
    }));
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

// The previous picture fades out while the new one fades in.
function showOnStage(image) {
  const last = $("stage").lastElementChild;
  // Moving it in the document would stop the transition, so it stays in place.
  while ($("stage").childElementCount > 1) $("stage").firstElementChild.remove();
  $("stage").append(image);
  if (!last) return;
  last.alt = "";
  last.classList.add("leaving");
  setTimeout(() => last.remove(), 600);
}

function viewerSizes(photo) {
  const byHeight = `${Math.round(100 * photo.width / photo.height)}vh`;
  return `(min-width: 40rem) and (min-aspect-ratio: 5/4) min(80vw, ${byHeight}), min(100vw, ${byHeight})`;
}

function step(offset) {
  const target = visible[visible.indexOf(current) + offset];
  if (target) go(address(gallery, target), { replace: true, state: history.state });
}

function closeViewer() {
  if (!current) return;
  if (history.state?.opened) history.back();
  else go(address(gallery, null), { replace: true });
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
    ({ galleries, photos } = await response.json());
  } catch {
    $("status").textContent = "Die Fotos konnten nicht geladen werden. Bitte lade die Seite neu.";
    return;
  }
  galleries.sort((a, b) => a.name.localeCompare(b.name, "de"));
  const spreads = [];
  for (let i = 0; i < galleries.length; i += 2) spreads.push(createSpread(galleries.slice(i, i + 2), i / 2));
  $("galleries").replaceChildren(...spreads);
  for (const id of ["back", "tab"]) onPlainClick($(id), () => { if (gallery) openPage(address(null, null)); });
  window.addEventListener("popstate", render);
  render();
}

start();
