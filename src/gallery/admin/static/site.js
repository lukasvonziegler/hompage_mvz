"use strict";

// Replacing a picture reloads the page, so ask before typed text is lost.
const texts = document.getElementById("texts");
let saving = false;

function changed() {
  return [...texts.elements].some((field) => "defaultValue" in field && field.value !== field.defaultValue);
}

texts.addEventListener("submit", () => { saving = true; });
window.addEventListener("beforeunload", (event) => {
  if (!saving && changed()) event.preventDefault();
});
