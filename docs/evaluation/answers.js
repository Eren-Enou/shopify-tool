// Collects the answers of a page as plain text. Nothing is sent anywhere.
"use strict";

function answers() {
  const lines = [document.title, ""];
  for (const set of document.querySelectorAll("fieldset")) {
    const given = [];
    for (const field of set.querySelectorAll("input, textarea")) {
      const typed = field.type === "text" || field.tagName === "TEXTAREA";
      if (typed ? field.value.trim() : field.checked) {
        given.push(typed ? field.value.trim() : field.parentElement.textContent.trim());
      }
    }
    lines.push(set.querySelector("legend").textContent.trim());
    lines.push("  " + (given.join("; ") || "(no answer)"), "");
  }
  return lines.join("\r\n");
}

let unsaved = false;
document.addEventListener("input", () => { unsaved = true; });
window.addEventListener("beforeunload", (event) => { if (unsaved) event.preventDefault(); });

document.getElementById("save").addEventListener("click", () => {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\ufeff" + answers()], { type: "text/plain" }));
  link.download = document.body.dataset.file;
  link.click();
  unsaved = false;
  document.getElementById("done").textContent =
    "Saved to your downloads folder. Read it, then send it to the person who gave you this package.";
});
