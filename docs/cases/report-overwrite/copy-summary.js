const field = document.getElementById("pr-markdown");
const button = document.getElementById("copy-summary");
const status = document.getElementById("copy-status");
button.hidden = false;
button.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(field.value);
    status.textContent = "Copied.";
  } catch {
    field.focus();
    field.select();
    status.textContent = "Markdown selected. Use your device’s copy command.";
  }
});
