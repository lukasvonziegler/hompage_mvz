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
