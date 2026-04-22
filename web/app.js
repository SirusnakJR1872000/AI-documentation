const $ = (sel) => document.querySelector(sel);

const genForm = $("#genForm");
const statusEl = $("#status");
const previewEl = $("#preview");
const downloadBtn = $("#downloadBtn");
const clearBtn = $("#clearBtn");
const fillSampleBtn = $("#fillSampleBtn");
const fileNamesEl = $("#fileNames");

let lastDocBlob = null;
let lastFilename = "Generated Documentation.docx";

function setStatus(msg, kind = "muted") {
  statusEl.className = `status ${kind}`;
  statusEl.textContent = msg || "";
}

function setPreviewLoading() {
  previewEl.innerHTML = `<div class="preview-empty">Generating… this can take a bit depending on the model.</div>`;
}

function setPreviewHTML(html) {
  previewEl.innerHTML = `<div class="doc">${html}</div>`;
}

function resetPreview() {
  previewEl.innerHTML = `<div class="preview-empty">Generate a document to see a preview here.</div>`;
}

async function renderDocxPreview(blob) {
  const arrayBuffer = await blob.arrayBuffer();
  const result = await window.mammoth.convertToHtml({ arrayBuffer });
  setPreviewHTML(result.value || "<p>(No content)</p>");
}

function toFormData(form) {
  const fd = new FormData();
  const title = form.elements["title"].value || "Project Documentation";
  const summary = form.elements["summary"].value || "";
  const notes = form.elements["notes"].value || "";
  const template = form.elements["template"].value;
  fd.append("title", title);
  fd.append("summary", summary);
  fd.append("notes", notes);
  fd.append("template", template);

  const files = form.elements["files"].files || [];
  for (const f of files) fd.append("files", f, f.name);
  return fd;
}

genForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  setStatus("");
  downloadBtn.disabled = true;
  lastDocBlob = null;
  setPreviewLoading();

  try {
    const fd = toFormData(genForm);
    setStatus("Running 3-model debate and generating the Word document… (can take a few minutes)");

    const resp = await fetch("/api/generate", { method: "POST", body: fd });
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(txt || `Request failed (${resp.status})`);
    }

    const cd = resp.headers.get("content-disposition") || "";
    const match = cd.match(/filename=\"?([^\";]+)\"?/i);
    if (match && match[1]) lastFilename = match[1];

    const blob = await resp.blob();
    lastDocBlob = blob;
    downloadBtn.disabled = false;
    setStatus("Generated. Preview ready and file available for download.");

    await renderDocxPreview(blob);
  } catch (err) {
    resetPreview();
    setStatus(`Error: ${err?.message || String(err)}`);
  }
});

downloadBtn.addEventListener("click", async () => {
  if (!lastDocBlob) return;
  const url = URL.createObjectURL(lastDocBlob);
  const a = document.createElement("a");
  a.href = url;
  a.download = lastFilename || "Generated Documentation.docx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

clearBtn.addEventListener("click", () => {
  genForm.reset();
  setStatus("");
  downloadBtn.disabled = true;
  lastDocBlob = null;
  if (fileNamesEl) fileNamesEl.textContent = "No files chosen";
  resetPreview();
});

fillSampleBtn.addEventListener("click", () => {
  genForm.elements["title"].value = "Intelligent Automation & AI Transformation";
  genForm.elements["summary"].value =
    "Built an AI-assisted documentation generator that converts working notes and code context into a fully formatted Word document using a master template.";
  genForm.elements["notes"].value =
    "- Collected user working notes and optional code files\n" +
    "- Used an OpenRouter LLM to generate structured content per template section\n" +
    "- Inserted generated content under each heading in a .docx template\n" +
    "- Added a web UI with split input + preview + download\n" +
    "\n" +
    "Assumptions:\n" +
    "- Users provide high-level steps and key decisions; the agent fills missing details with labeled assumptions.";
});

genForm.elements["files"]?.addEventListener("change", (e) => {
  if (!fileNamesEl) return;
  const files = e.target.files || [];
  if (!files.length) {
    fileNamesEl.textContent = "No files chosen";
    return;
  }
  const names = Array.from(files).map((f) => f.name);
  fileNamesEl.textContent = names.join(", ");
});

