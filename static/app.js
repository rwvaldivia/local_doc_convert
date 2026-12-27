const messages = JSON.parse(document.querySelector("#messages").textContent);
const fileInput = document.querySelector("#file-input");
const dropZone = document.querySelector("#drop-zone");
const dropTitle = document.querySelector("#drop-title");
const dropSubtitle = document.querySelector("#drop-subtitle");
const sourceSelect = document.querySelector("#source-format");
const targetSelect = document.querySelector("#target-format");
const convertButton = document.querySelector("#convert-button");
const statusMessage = document.querySelector("#status-message");

let selectedFile = null;
let sourceFormats = [];

function setStatus(message, isError = true) {
  statusMessage.textContent = message;
  statusMessage.classList.toggle("is-success", !isError);
}

function fillSelect(select, formats, placeholder) {
  select.replaceChildren(new Option(placeholder, ""));
  formats.forEach(({ value, label }) => select.add(new Option(label, value)));
}

async function loadFormats() {
  const response = await fetch("/api/formats");
  if (!response.ok) throw new Error(messages["script.formats_failed"]);
  const data = await response.json();
  sourceFormats = data.sources;
  fillSelect(sourceSelect, sourceFormats, messages["script.pick_file"]);
}

async function loadTargets(format) {
  const response = await fetch(`/api/formats?source=${encodeURIComponent(format)}`);
  if (!response.ok) throw new Error(messages["script.formats_failed"]);
  return (await response.json()).targets || [];
}

async function setFile(file) {
  if (!file) return;
  selectedFile = file;
  targetSelect.disabled = true;
  fillSelect(targetSelect, [], messages["script.pick_format"]);
  convertButton.disabled = true;
  dropTitle.textContent = file.name;
  dropSubtitle.textContent = messages["script.checking"];
  setStatus("");

  try {
    await formatsReady;
  } catch (error) {
    if (selectedFile === file) setStatus(error.message);
    return;
  }
  if (selectedFile !== file) return;

  const extension = file.name.split(".").pop().toLowerCase();
  const format = sourceFormats.find((item) => item.value === extension);
  const size = (file.size / 1024 / 1024).toLocaleString(document.documentElement.lang, {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
  const formatName = document.createElement("span");
  formatName.textContent = format ? format.label : extension.toUpperCase();
  dropSubtitle.replaceChildren(formatName, ` · ${size} MB`);
  sourceSelect.value = format ? format.value : "";

  if (!format) {
    selectedFile = null;
    setStatus(messages["script.unsupported"]);
    return;
  }

  let targets;
  try {
    targets = await loadTargets(format.value);
  } catch (error) {
    if (selectedFile === file) setStatus(error.message);
    return;
  }
  // Another file may have been chosen while waiting for the response.
  if (selectedFile !== file) return;
  fillSelect(targetSelect, targets, messages["script.pick_format"]);
  targetSelect.disabled = !targets.length;
  if (!targets.length) setStatus(messages["script.unsupported"]);
  updateButton();
}

function updateButton() {
  convertButton.disabled = !selectedFile || !sourceSelect.value || !targetSelect.value;
}

fileInput.addEventListener("change", () => setFile(fileInput.files[0]));
targetSelect.addEventListener("change", updateButton);

const themeToggle = document.querySelector("#theme-toggle");
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  themeToggle.setAttribute("aria-pressed", String(theme === "dark"));
  document.querySelector('meta[name="theme-color"]').content =
    getComputedStyle(document.documentElement).getPropertyValue("--background").trim();
}
applyTheme(document.documentElement.dataset.theme);
themeToggle.addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(theme);
  try { localStorage.setItem("theme", theme); } catch { /* storage may be blocked */ }
});

const languageSelect = document.querySelector("#language");
languageSelect.addEventListener("change", () => languageSelect.form.submit());

dropZone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    fileInput.click();
  }
});
["dragenter", "dragover"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add("is-dragging");
  });
});
["dragleave", "drop"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove("is-dragging");
  });
});
dropZone.addEventListener("drop", (event) => setFile(event.dataTransfer.files[0]));

convertButton.addEventListener("click", async () => {
  if (!selectedFile || !targetSelect.value) return;
  const file = selectedFile;
  const target = targetSelect.value;
  convertButton.disabled = true;
  convertButton.classList.add("is-loading");
  convertButton.querySelector("span").textContent = messages["script.converting"];
  setStatus(messages["script.processing"], false);
  try {
    const body = new FormData();
    body.append("file", file);
    body.append("target", target);
    const response = await fetch("/api/convert", { method: "POST", body });
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(result.error || messages["script.failed"]);
    }
    const blob = await response.blob();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${file.name.replace(/\.[^.]*$/, "") || messages["script.default_name"]}.${target}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    setStatus(messages["script.done"], false);
  } catch (error) {
    setStatus(error.message);
  } finally {
    convertButton.classList.remove("is-loading");
    convertButton.querySelector("span").textContent = messages["script.convert"];
    updateButton();
  }
});

const formatsReady = loadFormats();
formatsReady.catch((error) => setStatus(error.message));
