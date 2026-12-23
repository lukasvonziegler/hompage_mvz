"use strict";

const folderForm = document.getElementById("folder-form");
const folderError = document.getElementById("folder-error");
const gallery = document.getElementById("gallery");
const drop = document.getElementById("drop");
const files = document.getElementById("files");
const uploadStatus = document.getElementById("upload-status");
const uploadErrors = document.getElementById("upload-errors");

folderForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  folderError.textContent = "";
  try {
    const body = new FormData(folderForm);
    body.append("gallery", gallery.value);
    await post("/import/folder", body);
    await followJob();
  } catch (error) {
    folderError.textContent = error.message;
  }
});

let queue = Promise.resolve();

async function upload(list, target) {
  const counts = { imported: 0, duplicate: 0, skipped: 0, failed: 0 };
  uploadErrors.replaceChildren();
  for (const [index, file] of list.entries()) {
    uploadStatus.textContent = `Importing ${index + 1} of ${list.length}…`;
    const body = new FormData();
    body.append("file", file);
    body.append("gallery", target);
    let result;
    try {
      result = await post("/import/file", body);
    } catch (error) {
      result = { status: "failed", error: error.message };
    }
    counts[result.status] += 1;
    if (result.status === "failed") {
      const item = document.createElement("li");
      item.textContent = `${file.name}: ${result.error}`;
      uploadErrors.append(item);
    }
  }
  uploadStatus.textContent = `${counts.imported} imported, ${counts.duplicate} already known, ${counts.skipped} skipped (not JPEG), ${counts.failed} failed`;
}

function enqueue(list) {
  const target = gallery.value; // as chosen now, even if the upload has to wait
  if (list.length) queue = queue.then(() => upload([...list], target));
}

files.addEventListener("change", () => { enqueue([...files.files]); files.value = ""; });
// Also outside the box, so a missed drop does not open the photo instead.
document.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
document.addEventListener("dragleave", (event) => { if (!event.relatedTarget) drop.classList.remove("over"); });
document.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  enqueue([...event.dataTransfer.files]);
});
