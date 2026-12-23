"use strict";

async function post(url, body) {
  const options = { method: "POST" };
  if (body instanceof FormData) {
    options.body = body;
  } else if (body) {
    options.body = JSON.stringify(body);
    options.headers = { "Content-Type": "application/json" };
  }
  const response = await fetch(url, options);
  if (!response.ok) {
    throw new Error(response.status < 500 ? await response.text() : "Something went wrong. See the terminal for details.");
  }
  return response.json();
}

// --- Background task shown in the header ---

const jobStatus = document.getElementById("job");
const buildButton = document.getElementById("build");

function showJob(job) {
  jobStatus.classList.toggle("failed", job.failed);
  if (job.running) {
    jobStatus.textContent = `${job.name}: ${job.done} / ${job.total}`;
  } else {
    jobStatus.textContent = job.message ? `${job.name}: ${job.message}` : "";
  }
  buildButton.disabled = job.running;
}

async function followJob() {
  for (;;) {
    let job;
    try {
      job = await (await fetch("/job")).json();
    } catch {
      jobStatus.textContent = "The admin server is not running.";
      return null;
    }
    showJob(job);
    if (!job.running) return job;
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

buildButton.addEventListener("click", async () => {
  buildButton.disabled = true;
  try {
    await post("/build");
  } catch (error) {
    jobStatus.textContent = error.message;
    buildButton.disabled = false;
    return;
  }
  followJob();
});

fetch("/job").then((response) => response.json()).then((job) => {
  if (job.running) followJob();
});

// --- Confirmation before final actions ---

for (const form of document.querySelectorAll("form[data-confirm]")) {
  form.addEventListener("submit", (event) => {
    if (!confirm(form.dataset.confirm)) event.preventDefault();
  });
}

// --- Existing tags offered below a tag field ---

function setUpTagField(input) {
  const names = JSON.parse(input.dataset.tags);
  const box = document.createElement("div");
  box.className = "suggestions";
  input.closest("label").after(box);
  // In the bulk form the buttons belong below the whole row.
  if (input.form.id === "tag-form") input.form.append(box);

  const parts = () => input.value.split(",").map((part) => part.trim());
  const same = (a, b) => a.localeCompare(b, undefined, { sensitivity: "accent" }) === 0;

  function render() {
    const entered = parts();
    const typing = entered.at(-1).toLowerCase();
    const complete = names.some((name) => same(name, typing));
    box.replaceChildren(...names
      .filter((name) => entered.some((part) => same(part, name)) || complete || name.toLowerCase().includes(typing))
      .map((name) => {
        const button = document.createElement("button");
        const active = entered.some((part) => same(part, name));
        button.type = "button";
        button.textContent = name;
        button.setAttribute("aria-pressed", active);
        button.addEventListener("click", () => toggle(name, active));
        return button;
      }));
    box.hidden = !box.childElementCount;
  }

  function toggle(name, active) {
    let list = parts();
    if (active) {
      list = list.filter((part) => !same(part, name));
    } else {
      const last = list.at(-1);
      // Replace a half-typed name, but keep a finished one.
      if (!names.some((known) => same(known, last)) && name.toLowerCase().includes(last.toLowerCase())) list.pop();
      list.push(name);
    }
    list = list.filter(Boolean);
    input.value = list.length ? `${list.join(", ")}, ` : "";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
  }

  input.addEventListener("input", render);
  render();
}

for (const input of document.querySelectorAll("input[data-tags]")) setUpTagField(input);
