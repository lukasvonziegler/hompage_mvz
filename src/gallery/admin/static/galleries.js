"use strict";

// Moves galleries up and down. Each gallery is a <tbody>. The page is not
// reloaded, so text that is not saved yet stays in the other fields.

const table = document.getElementById("galleries");
const orderError = document.getElementById("order-error");

function order() {
  return [...table.tBodies].map((body) => Number(body.dataset.id));
}

function updateButtons() {
  for (const body of table.tBodies) {
    body.querySelector("[data-move=up]").disabled = body === table.tBodies[0];
    body.querySelector("[data-move=down]").disabled = body === table.tBodies[table.tBodies.length - 1];
  }
}

let saved = table ? order() : [];
let saving = Promise.resolve();

// One request at a time, so that the last click wins.
function saveOrder() {
  saving = saving.then(async () => {
    const ids = order();
    if (ids.join() === saved.join()) return;
    try {
      await post("/galleries/order", { ids });
      saved = ids;
      orderError.textContent = "";
    } catch (error) {
      const bodies = new Map([...table.tBodies].map((body) => [Number(body.dataset.id), body]));
      table.append(...saved.map((id) => bodies.get(id)));
      updateButtons();
      orderError.textContent = `The order was not saved. ${error.message}`;
      orderError.scrollIntoView({ block: "nearest" });
    }
  });
}

table?.addEventListener("click", (event) => {
  const button = event.target.closest("[data-move]");
  if (!button) return;
  const body = button.closest("tbody");
  if (button.dataset.move === "up") body.previousElementSibling.before(body);
  else body.nextElementSibling.after(body);
  updateButtons();
  // Moving takes the focus away. At either end only the other button is left.
  (button.disabled ? body.querySelector("[data-move]:enabled") : button).focus();
  saveOrder();
});
