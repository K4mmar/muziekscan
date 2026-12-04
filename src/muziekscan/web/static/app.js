/* MuziekScan Frontend Controller */

let pendingFiles = [];
let musescoreInstruments = [];
let lastSplitResults = [];
let activeResultData = null;
let activePreviewMode = "musescore";
let lightboxScale = 1.0;
const currentFolderPath = { samples: "", output: "" };

/* --- Theme (Light Frost default + Dark toggle) --- */
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("muziekscan_theme", theme);
  const sun = document.getElementById("themeIconSun");
  const moon = document.getElementById("themeIconMoon");
  if (sun && moon) {
    sun.style.display = theme === "dark" ? "block" : "none";
    moon.style.display = theme === "dark" ? "none" : "block";
  }
}

function toggleTheme() {
  const cur = document.documentElement.getAttribute("data-theme") || "light";
  applyTheme(cur === "dark" ? "light" : "dark");
}

applyTheme(localStorage.getItem("muziekscan_theme") || "light");

/* --- Toast Notifications --- */
function showToast(message) {
  const container = document.getElementById("toastContainer");
  if (!container) return;
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s ease";
    setTimeout(() => el.remove(), 260);
  }, 3000);
}

/* --- Navigation (Desktop pills + Mobile bottom bar) --- */
function switchTab(name) {
  document.querySelectorAll(".panel").forEach(p => p.classList.remove("active"));
  const target = document.getElementById("tab-" + name);
  if (target) target.classList.add("active");

  document.querySelectorAll("[data-tab]").forEach(btn => {
    btn.classList.toggle("active", btn.getAttribute("data-tab") === name);
  });

  if (name === "files") refreshAllFolders();
  if (name === "status") loadStatusPage();
  if (name === "scan") loadRecentList();
}

/* --- Safe JSON parser --- */
async function parseJsonSafe(resp) {
  const txt = await resp.text();
  try {
    return JSON.parse(txt);
  } catch {
    throw new Error(`Server antwoordde met HTTP ${resp.status}: ${txt.slice(0, 180)}`);
  }
}

/* --- Instruments Catalog & Searchable Picker --- */
async function loadInstrumentsCatalog() {
  try {
    const resp = await fetch("/api/instruments");
    const data = await parseJsonSafe(resp);
    musescoreInstruments = data.instruments || [];
  } catch {
    musescoreInstruments = [];
  }
}

function openInstrumentDropdown() {
  filterInstrumentDropdown(document.getElementById("instrumentSearch").value);
}

function filterInstrumentDropdown(query) {
  const dd = document.getElementById("instrumentDropdown");
  const q = (query || "").trim().toLowerCase();
  const matches = musescoreInstruments.filter(inst => {
    if (!q) return true;
    const hay = [inst.id, inst.label_nl, inst.musescore_name, inst.category, ...(inst.keywords || [])]
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });

  const autoOption = `
    <div class="inst-option" onmousedown="selectInstrument('', '')">
      <strong>Automatisch herkennen (uit bladmuziek)</strong>
      <div class="inst-sub">Gebruikt de partijnaam uit de kop van het blad</div>
    </div>
  `;
  const rows = matches.slice(0, 22).map(inst => `
    <div class="inst-option" onmousedown="selectInstrument('${escapeJs(inst.id)}', '${escapeJs(inst.label_nl)}')">
      <strong>${escapeHtml(inst.label_nl)}</strong>
      <div class="inst-sub">MuseScore: ${escapeHtml(inst.musescore_name)} &middot; ${escapeHtml(inst.category)}</div>
    </div>
  `).join("");

  dd.innerHTML = autoOption + (rows || '<div class="inst-option muted">Geen MuseScore-instrument gevonden.</div>');
  dd.style.display = "block";
}

function selectInstrument(id, label) {
  document.getElementById("instrumentId").value = id;
  document.getElementById("instrumentSearch").value = label;
  document.getElementById("instrumentClearBtn").style.display = id ? "grid" : "none";
  document.getElementById("instrumentDropdown").style.display = "none";
}

function clearInstrumentSelection() {
  selectInstrument("", "");
}

document.addEventListener("click", e => {
  if (!e.target.closest(".inst-picker")) {
    const dd = document.getElementById("instrumentDropdown");
    if (dd) dd.style.display = "none";
  }
});

/* --- Dropzone, Camera & Drag-to-Reorder Pending Pages --- */
const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("fileInput");
const cameraInput = document.getElementById("cameraInput");

dropzone.addEventListener("click", () => fileInput.click());
dropzone.addEventListener("dragover", e => { e.preventDefault(); dropzone.classList.add("dragover"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", e => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  addFiles(e.dataTransfer.files);
});
fileInput.addEventListener("change", e => { addFiles(e.target.files); e.target.value = ""; });
cameraInput.addEventListener("change", e => { addFiles(e.target.files); e.target.value = ""; });

function addFiles(fileList) {
  if (!fileList || !fileList.length) return;
  for (const f of fileList) pendingFiles.push(f);
  renderPendingFiles();
  showToast(`${fileList.length} bestand(en) klaargezet`);
}

function removePending(idx) {
  pendingFiles.splice(idx, 1);
  renderPendingFiles();
}

function movePending(idx, dir) {
  const next = idx + dir;
  if (next < 0 || next >= pendingFiles.length) return;
  const tmp = pendingFiles[idx];
  pendingFiles[idx] = pendingFiles[next];
  pendingFiles[next] = tmp;
  renderPendingFiles();
}

let dragSrcIdx = null;
function renderPendingFiles() {
  const ul = document.getElementById("selectedFiles");
  ul.innerHTML = pendingFiles.map((f, i) => `
    <li class="file-item" draggable="true"
        ondragstart="dragSrcIdx=${i}; this.classList.add('dragging')"
        ondragend="this.classList.remove('dragging')"
        ondragover="event.preventDefault()"
        ondrop="handlePendingDrop(${i})">
      <div class="file-item-left">
        <span class="badge badge-info">${i + 1}</span>
        <span class="file-item-name">${escapeHtml(f.name)}</span>
        <span class="muted">(${formatBytes(f.size)})</span>
      </div>
      <div style="display:flex; gap:0.3rem; flex-shrink:0;">
        ${pendingFiles.length > 1 ? `<button type="button" class="btn btn-ghost btn-sm" onclick="movePending(${i}, -1)" title="Omhoog">&uarr;</button><button type="button" class="btn btn-ghost btn-sm" onclick="movePending(${i}, 1)" title="Omlaag">&darr;</button>` : ""}
        <button type="button" class="btn btn-danger" onclick="removePending(${i})">Verwijder</button>
      </div>
    </li>
  `).join("");
}

function handlePendingDrop(targetIdx) {
  if (dragSrcIdx === null || dragSrcIdx === targetIdx) return;
  const [moved] = pendingFiles.splice(dragSrcIdx, 1);
  pendingFiles.splice(targetIdx, 0, moved);
  dragSrcIdx = null;
  renderPendingFiles();
}

/* --- 4-Step Animated Progress Stepper --- */
function updateStepper(elapsedSec, finished = false) {
  const card = document.getElementById("stepperCard");
  const timer = document.getElementById("stepperTimer");
  const title = document.getElementById("stepperTitle");
  card.style.display = "block";
  timer.textContent = `${Math.round(elapsedSec)}s`;

  const nodes = [1, 2, 3, 4].map(n => document.getElementById("stepNode" + n));
  nodes.forEach(n => n.classList.remove("active", "done"));

  if (finished) {
    nodes.forEach(n => n.classList.add("done"));
    title.textContent = "Conversie voltooid!";
    return;
  }

  let activeIdx = 0;
  if (elapsedSec >= 4) activeIdx = 1;
  if (elapsedSec >= 24) activeIdx = 2;
  if (elapsedSec >= 38) activeIdx = 3;

  const titles = [
    "Rechtzetten & ontgolven...",
    "Notatie herkennen...",
    "Maattelling & voortekens controleren...",
    "Bestand & preview maken...",
  ];
  title.textContent = titles[activeIdx];
  for (let i = 0; i < 4; i++) {
    if (i < activeIdx) nodes[i].classList.add("done");
    else if (i === activeIdx) nodes[i].classList.add("active");
  }
}

async function pollJob(jobId) {
  while (true) {
    await new Promise(r => setTimeout(r, 1500));
    const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
    const job = await parseJsonSafe(resp);
    if (!resp.ok) throw new Error(job.detail || "Fout bij ophalen taakstatus");
    if (job.status === "done") {
      updateStepper(job.elapsed_seconds, true);
      return job.result;
    }
    if (job.status === "error") throw new Error(job.error || "Conversie mislukt");
    updateStepper(job.elapsed_seconds, false);
  }
}

/* --- Run Conversion --- */
async function runConvert() {
  if (!pendingFiles.length) {
    showToast("Kies of sleep eerst een foto of PDF");
    return;
  }
  const btn = document.getElementById("convertBtn");
  const errBanner = document.getElementById("errorBanner");
  btn.disabled = true;
  errBanner.style.display = "none";
  updateStepper(0, false);

  const fd = new FormData();
  pendingFiles.forEach(f => fd.append("files", f));
  fd.append("job_name", document.getElementById("jobName").value);
  fd.append("samples_subdir", currentFolderPath.samples || "");
  fd.append("output_subdir", currentFolderPath.output || "");
  fd.append("engine", document.getElementById("engineSelect").value);
  fd.append("mode", document.getElementById("modeSelect").value);
  fd.append("cue_mode", document.getElementById("cueModeSelect").value);
  fd.append("instrument_id", document.getElementById("instrumentId").value || document.getElementById("instrumentSearch").value.trim());
  fd.append("enable_ocr", document.getElementById("ocrCheck").checked ? "true" : "false");
  fd.append("split_songs", document.getElementById("splitSongsCheck").checked ? "true" : "false");
  fd.append("save_to_samples", document.getElementById("saveSamplesCheck").checked ? "true" : "false");

  try {
    const resp = await fetch("/api/jobs/convert", { method: "POST", body: fd });
    const startData = await parseJsonSafe(resp);
    if (!resp.ok) throw new Error(startData.detail || "Taak starten mislukt");
    const data = await pollJob(startData.job_id);
    renderResult(data);
    loadRecentList();
    showToast("Klaar! Je MuseScore-bestand staat klaar.");
    document.getElementById("resultCard").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    document.getElementById("stepperCard").style.display = "none";
    errBanner.textContent = `Fout: ${err.message}`;
    errBanner.style.display = "block";
  } finally {
    btn.disabled = false;
  }
}

function instrumentBadgeMeta(instText) {
  const low = (instText || "").toLowerCase();
  if (/sax|klar|clar|fluit|flute|hobo|oboe|fagot|bassoon|picc/.test(low)) {
    return {
      cls: "woodwind",
      svg: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
    };
  }
  if (/tromp|trump|bugel|flugel|cornet|hoorn|horn|tomb|pos|euph|barit|tuba|bas/.test(low)) {
    return {
      cls: "brass",
      svg: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 11l14-5v12L3 13v-2z"/><path d="M17 6c2.5 0 4 2.5 4 6s-1.5 6-4 6"/><path d="M7 13v4"/></svg>',
    };
  }
  if (/viool|violin|viola|cello|contrabas|gitaar|guitar/.test(low)) {
    return {
      cls: "strings",
      svg: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v18"/><path d="M8 7c0-2 8-2 8 0s-2 3-4 4-4 2-4 5 8 3 8 0"/></svg>',
    };
  }
  if (/piano|accord|klok|xylo|marimba/.test(low)) {
    return {
      cls: "keys",
      svg: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v8M11 5v8M15 5v8M19 5v8"/></svg>',
    };
  }
  return {
    cls: "",
    svg: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
  };
}

/* --- Recent Conversions List --- */
async function loadRecentList() {
  const box = document.getElementById("recentList");
  try {
    const resp = await fetch("/api/recent?limit=8");
    const data = await parseJsonSafe(resp);
    const items = data.items || [];
    if (!items.length) {
      box.innerHTML = '<div class="muted">Nog geen bestanden.</div>';
      return;
    }
    box.innerHTML = items.map(it => {
      const badge = instrumentBadgeMeta(it.instrument);
      const okBadge = it.flagged_measures === 0
        ? `<span class="badge badge-ok">${it.valid_measures}/${it.total_measures}</span>`
        : `<span class="badge badge-warn">${it.flagged_measures} check</span>`;
      return `
        <div class="recent-row" onclick="openRecent('${escapeJs(it.report_file)}')">
          <div class="recent-icon ${badge.cls}" aria-hidden="true">${badge.svg}</div>
          <div class="recent-info">
            <div class="recent-title">${escapeHtml(it.title)}</div>
            <div class="recent-sub">${escapeHtml(it.instrument || it.modified_at)}</div>
          </div>
          <div class="recent-right" onclick="event.stopPropagation()">
            ${okBadge}
            ${it.mxl_download_url ? `<a class="icon-btn-sm" href="${it.mxl_download_url}" download title="Download .mxl" aria-label="Download .mxl"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg></a>` : ""}
          </div>
        </div>
      `;
    }).join("");
  } catch {
    box.innerHTML = '<div class="muted">Laden mislukt.</div>';
  }
}

async function openRecent(reportFile) {
  try {
    const resp = await fetch(`/api/recent/${encodeURIComponent(reportFile)}`);
    const data = await parseJsonSafe(resp);
    if (!resp.ok) throw new Error(data.detail || "Kon rapport niet openen");
    renderResult(data);
    document.getElementById("resultCard").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    showToast(err.message);
  }
}

/* --- Result Rendering & Interactive Preview Switcher --- */
function renderResult(data) {
  const bar = document.getElementById("multiSongBar");
  if (data.split_results && data.split_results.length > 1) {
    lastSplitResults = data.split_results;
    bar.style.display = "block";
    document.getElementById("multiSongSummary").textContent =
      `${lastSplitResults.length} losse nummers herkend en apart geëxporteerd`;
    document.getElementById("multiSongTabs").innerHTML = lastSplitResults.map((sr, i) => `
      <button class="seg-btn ${i === 0 ? "active" : ""}" onclick="selectSplitSong(${i}, this)">
        ${escapeHtml(sr.header_metadata?.title || sr.job_name)}
      </button>
    `).join("");
    renderSingleResult(lastSplitResults[0]);
  } else {
    lastSplitResults = [];
    bar.style.display = "none";
    renderSingleResult(data);
  }
}

function selectSplitSong(idx, btn) {
  document.querySelectorAll("#multiSongTabs .seg-btn").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  renderSingleResult(lastSplitResults[idx]);
}

function renderSingleResult(data) {
  activeResultData = data;
  document.getElementById("resultCard").style.display = "block";
  document.getElementById("resTitle").textContent = data.header_metadata?.title || data.job_name;

  const dlMxl = document.getElementById("dlMxl");
  const dlXml = document.getElementById("dlXml");
  const dlReport = document.getElementById("dlReport");
  dlMxl.href = data.mxl_download_url || "#";
  dlMxl.style.display = data.mxl_download_url ? "inline-flex" : "none";
  dlXml.href = data.musicxml_download_url || "#";
  dlXml.style.display = data.musicxml_download_url ? "inline-flex" : "none";
  dlReport.href = data.report_download_url || "#";
  dlReport.style.display = data.report_download_url ? "inline-flex" : "none";

  const hm = data.header_metadata || {};
  const cs = data.consensus_stats || {};
  const ar = data.audit_report || {};
  const metaParts = [];
  if (hm.composer) metaParts.push(`<strong>Componist:</strong> ${escapeHtml(hm.composer)}`);
  if (hm.arranger) metaParts.push(`<strong>Arrangeur:</strong> ${escapeHtml(hm.arranger)}`);
  if (ar.detected_instrument) metaParts.push(`<strong>Instrument:</strong> ${escapeHtml(ar.detected_instrument)}`);
  else if (hm.part_name) metaParts.push(`<strong>Partij:</strong> ${escapeHtml(hm.part_name)}`);
  if (hm.tempo_text) metaParts.push(`<strong>Tempo:</strong> ${escapeHtml(hm.tempo_text)}`);
  if (cs.enabled) metaParts.push(`<strong>Consensus:</strong> ${cs.wedges_enriched || 0} haarspelden, ${cs.measures_replaced || 0} hersteld`);
  document.getElementById("resMeta").innerHTML = metaParts.join(" &nbsp;&middot;&nbsp; ") || `Engine: ${escapeHtml(data.engine_name || "auto")}`;

  document.getElementById("resStats").innerHTML = `
    <div class="kpi-box"><div class="kpi-val">${ar.total_measures || 0}</div><div class="kpi-lbl">Maten</div></div>
    <div class="kpi-box"><div class="kpi-val" style="color:var(--ok)">${ar.valid_measures || 0}</div><div class="kpi-lbl">Kloppend</div></div>
    <div class="kpi-box"><div class="kpi-val" style="color:var(--accent-sky)">${ar.cue_measures || 0}</div><div class="kpi-lbl">Stichnoten</div></div>
    <div class="kpi-box"><div class="kpi-val" style="color:var(--warn)">${ar.auto_fixed_measures || 0}</div><div class="kpi-lbl">Hersteld</div></div>
    <div class="kpi-box"><div class="kpi-val" style="color:var(--err)">${ar.flagged_measures || 0}</div><div class="kpi-lbl">Check</div></div>
  `;

  const issuesDiv = document.getElementById("resIssues");
  if (!ar.issues || !ar.issues.length) {
    issuesDiv.innerHTML = '<span class="badge badge-ok">Alle maten kloppen exact met de maatsoort!</span>';
  } else {
    issuesDiv.innerHTML = `
      <table class="audit-table">
        <thead><tr><th>Maat</th><th>Status</th><th>Maatsoort</th><th>Melding</th></tr></thead>
        <tbody>
          ${ar.issues.map(i => `
            <tr>
              <td><strong>${i.measure_number}</strong></td>
              <td><span class="badge ${i.severity === "auto_fixed" ? "badge-warn" : (i.severity === "info" ? "badge-info" : "badge-err")}">${escapeHtml(i.severity)}</span></td>
              <td>${escapeHtml(i.time_signature)}</td>
              <td>${escapeHtml(i.message)}</td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  }

  renderPreviewStage();
}

function setPreviewMode(mode, btn) {
  activePreviewMode = mode;
  document.querySelectorAll("#previewModeTabs .seg-btn").forEach(b => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  renderPreviewStage();
}

function makePreviewFrame(caption, url) {
  return `
    <div class="preview-frame">
      <div class="preview-frame-head">
        <span>${escapeHtml(caption)}</span>
        <button type="button" class="btn btn-ghost btn-sm" onclick="openLightbox('${escapeJs(url)}', '${escapeJs(caption)}')">Vergroot</button>
      </div>
      <img src="${url}" alt="${escapeHtml(caption)}" onclick="openLightbox('${escapeJs(url)}', '${escapeJs(caption)}')" />
    </div>
  `;
}

function renderPreviewStage() {
  const stage = document.getElementById("previewStage");
  if (!activeResultData) return;

  const rendUrls = activeResultData.rendered_preview_urls || [];
  const pages = activeResultData.pages || [];
  stage.classList.toggle("side-by-side", activePreviewMode === "compare");

  if (activePreviewMode === "musescore") {
    stage.innerHTML = rendUrls.length
      ? rendUrls.map((u, idx) => makePreviewFrame(`MuseScore-notatie — Pagina ${idx + 1}`, u)).join("")
      : '<div class="muted">Geen Verovio-preview beschikbaar voor dit bestand.</div>';
  } else if (activePreviewMode === "opencv") {
    stage.innerHTML = pages.map(p =>
      p.preview_urls?.normalized
        ? makePreviewFrame(`Na OpenCV — Pagina ${p.page_index + 1} (scheefstand: ${p.skew_angle_deg}°, ontgolfd: ${p.dewarp_applied ? "ja" : "nee"})`, p.preview_urls.normalized)
        : ""
    ).join("") || '<div class="muted">Geen OpenCV-preview beschikbaar.</div>';
  } else if (activePreviewMode === "original") {
    stage.innerHTML = pages.map(p =>
      p.preview_urls?.original
        ? makePreviewFrame(`Origineel — Pagina ${p.page_index + 1} (${p.source_name})`, p.preview_urls.original)
        : ""
    ).join("") || '<div class="muted">Geen originele preview beschikbaar.</div>';
  } else if (activePreviewMode === "compare") {
    const left = pages[0]?.preview_urls?.normalized || pages[0]?.preview_urls?.original;
    const right = rendUrls[0];
    let html = "";
    if (left) html += makePreviewFrame("Invoer (na OpenCV)", left);
    if (right) html += makePreviewFrame("Gegenereerde MuseScore-notatie", right);
    stage.innerHTML = html || '<div class="muted">Geen vergelijking beschikbaar.</div>';
  }
}

/* --- Lightbox Zoom --- */
function openLightbox(url, caption) {
  lightboxScale = 1.0;
  document.getElementById("lightboxCaption").textContent = caption || "Preview";
  const img = document.getElementById("lightboxImg");
  img.src = url;
  img.style.transform = "scale(1)";
  document.getElementById("lightbox").classList.add("open");
}

function zoomLightbox(delta) {
  lightboxScale = Math.max(0.5, Math.min(3.0, lightboxScale + delta));
  document.getElementById("lightboxImg").style.transform = `scale(${lightboxScale})`;
}

function resetLightboxZoom() {
  lightboxScale = 1.0;
  document.getElementById("lightboxImg").style.transform = "scale(1)";
}

function closeLightbox(event) {
  if (event && event.target !== document.getElementById("lightbox")) return;
  document.getElementById("lightbox").classList.remove("open");
}

document.addEventListener("keydown", e => {
  if (e.key === "Escape") closeLightbox();
});

/* --- Remote Folder Manager (samples/ & output/) --- */
async function refreshAllFolders() {
  await Promise.all([refreshFolder("samples"), refreshFolder("output")]);
}

async function refreshFolder(kind) {
  const sub = currentFolderPath[kind] || "";
  const resp = await fetch(`/api/folders/${kind}?path=${encodeURIComponent(sub)}`);
  const data = await parseJsonSafe(resp);

  document.getElementById(`${kind}ZipBtn`).href = `/api/folders/${kind}/zip?path=${encodeURIComponent(sub)}`;
  renderBreadcrumbs(kind, sub);

  const folderRows = (data.folders || []).map(d => `
    <div class="file-item folder-row" onclick="openFolder('${kind}', '${escapeJs(d.path)}')">
      <div class="file-item-left">
        <span>&#128193;</span>
        <span class="file-item-name">${escapeHtml(d.name)}/</span>
        <span class="muted">(${d.item_count})</span>
      </div>
      <div style="display:flex; gap:0.35rem;" onclick="event.stopPropagation()">
        <a class="btn btn-secondary btn-sm" href="${d.zip_url}" download>ZIP</a>
        <button class="btn btn-ghost btn-sm" onclick="renameRemote('${kind}', '${escapeJs(d.path)}')">Hernoem</button>
        <button class="btn btn-danger" onclick="deleteRemote('${kind}', '${escapeJs(d.path)}', true)">&times;</button>
      </div>
    </div>
  `).join("");

  const fileRows = (data.files || []).map(f => {
    const left = kind === "samples"
      ? `<label class="file-item-left" style="cursor:pointer;">
           <input type="checkbox" class="sample-cb" value="${escapeHtml(f.path)}" />
           <span class="file-item-name">${escapeHtml(f.name)}</span>
           <span class="muted">(${formatBytes(f.size_bytes)})</span>
         </label>`
      : `<div class="file-item-left">
           <span class="file-item-name">${escapeHtml(f.name)}</span>
           <span class="muted">(${formatBytes(f.size_bytes)})</span>
         </div>`;
    return `
      <div class="file-item">
        ${left}
        <div style="display:flex; gap:0.35rem; flex-shrink:0;">
          <a class="btn ${kind === "output" ? "btn-primary" : "btn-secondary"} btn-sm" href="${f.download_url}" download>Download</a>
          <button class="btn btn-ghost btn-sm" onclick="renameRemote('${kind}', '${escapeJs(f.path)}')">Hernoem</button>
          <button class="btn btn-danger" onclick="deleteRemote('${kind}', '${escapeJs(f.path)}', false)">&times;</button>
        </div>
      </div>
    `;
  }).join("");

  const winPkg = kind === "output"
    ? (data.files || []).find(f => f.name === "MuziekScan-Windows.zip")
    : null;
  const winBanner = winPkg ? `
    <div class="file-item" style="border-color: var(--accent-soft); background: var(--accent-soft); margin-bottom: 0.45rem;">
      <div class="file-item-left">
        <span>&#128187;</span>
        <span class="file-item-name">${escapeHtml(winPkg.name)}</span>
        <span class="muted">(${formatBytes(winPkg.size_bytes)})</span>
      </div>
      <div style="display:flex; gap:0.35rem; flex-shrink:0;">
        <a class="btn btn-primary btn-sm" href="${winPkg.download_url}" download>Download Windows App</a>
      </div>
    </div>
  ` : "";

  document.getElementById(`${kind}List`).innerHTML =
    (winBanner + folderRows + fileRows) || '<div class="muted">Deze map is leeg.</div>';
}

function renderBreadcrumbs(kind, sub) {
  const parts = sub ? sub.split("/").filter(Boolean) : [];
  let html = `<span class="crumb" onclick="openFolder('${kind}', '')">${kind}/</span>`;
  let acc = "";
  parts.forEach(p => {
    acc = acc ? `${acc}/${p}` : p;
    const target = acc;
    html += ` / <span class="crumb" onclick="openFolder('${kind}', '${escapeJs(target)}')">${escapeHtml(p)}</span>`;
  });
  document.getElementById(`${kind}Breadcrumbs`).innerHTML = html;
}

function openFolder(kind, relPath) {
  currentFolderPath[kind] = relPath;
  refreshFolder(kind);
}

async function createNewFolder(kind) {
  const name = prompt(`Naam voor nieuwe submap in ${kind}/${currentFolderPath[kind] || ""}:`);
  if (!name || !name.trim()) return;
  const fullPath = currentFolderPath[kind] ? `${currentFolderPath[kind]}/${name.trim()}` : name.trim();
  const resp = await fetch(`/api/folders/${kind}/mkdir`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: fullPath }),
  });
  if (!resp.ok) {
    const d = await parseJsonSafe(resp);
    showToast(d.detail || "Map aanmaken mislukt");
  } else {
    showToast(`Map '${name.trim()}' aangemaakt`);
  }
  refreshFolder(kind);
}

async function renameRemote(kind, oldPath) {
  const newPath = prompt(`Nieuwe naam of pad binnen ${kind}/:`, oldPath);
  if (!newPath || !newPath.trim() || newPath.trim() === oldPath) return;
  const resp = await fetch(`/api/folders/${kind}/rename`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ old_path: oldPath, new_path: newPath.trim() }),
  });
  if (!resp.ok) {
    const d = await parseJsonSafe(resp);
    showToast(d.detail || "Hernoemen mislukt");
  } else {
    showToast("Naam gewijzigd");
  }
  refreshFolder(kind);
}

async function uploadToCurrentFolder(kind, fileList) {
  if (!fileList || !fileList.length) return;
  const fd = new FormData();
  for (const f of fileList) fd.append("files", f);
  const sub = currentFolderPath[kind] || "";
  const resp = await fetch(`/api/files/${kind}?path=${encodeURIComponent(sub)}`, { method: "POST", body: fd });
  if (!resp.ok) {
    const d = await parseJsonSafe(resp);
    showToast(d.detail || "Upload mislukt");
  } else {
    showToast(`${fileList.length} bestand(en) geüpload`);
  }
  refreshFolder(kind);
}

async function convertSelectedSamples() {
  const checked = [...document.querySelectorAll(".sample-cb:checked")].map(cb => cb.value);
  if (!checked.length) {
    showToast("Vink eerst een bestand aan in samples/");
    return;
  }
  switchTab("scan");
  const errBanner = document.getElementById("errorBanner");
  errBanner.style.display = "none";
  updateStepper(0, false);

  try {
    const resp = await fetch("/api/jobs/convert-from-samples", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filenames: checked,
        target_subdir: currentFolderPath.output || "",
        engine: document.getElementById("engineSelect").value,
        mode: document.getElementById("modeSelect").value,
        cue_mode: document.getElementById("cueModeSelect").value,
        instrument_id: document.getElementById("instrumentId").value || document.getElementById("instrumentSearch").value.trim() || null,
        enable_ocr: document.getElementById("ocrCheck").checked,
        split_songs: document.getElementById("splitSongsCheck").checked,
      }),
    });
    const startData = await parseJsonSafe(resp);
    if (!resp.ok) throw new Error(startData.detail || "Taak starten mislukt");
    const data = await pollJob(startData.job_id);
    renderResult(data);
    loadRecentList();
    showToast("Omzetting voltooid!");
  } catch (err) {
    document.getElementById("stepperCard").style.display = "none";
    errBanner.textContent = `Fout: ${err.message}`;
    errBanner.style.display = "block";
  }
}

async function deleteRemote(kind, relPath, isDir) {
  const label = isDir ? `map ${relPath} (inclusief inhoud)` : `bestand ${relPath}`;
  if (!confirm(`Weet je zeker dat je ${label} wilt verwijderen?`)) return;
  await fetch(`/api/folders/${kind}/item?path=${encodeURIComponent(relPath)}`, { method: "DELETE" });
  showToast("Verwijderd");
  refreshFolder(kind);
}

/* --- Status Page --- */
async function loadStatusPage() {
  const box = document.getElementById("statusCardContent");
  try {
    const resp = await fetch("/api/status");
    const st = await parseJsonSafe(resp);
    const enginesHtml = Object.entries(st.engines || {}).map(([name, ok]) =>
      `<span class="badge ${ok ? "badge-ok" : "badge-warn"}">${escapeHtml(name)}: ${ok ? "actief" : "niet geïnstalleerd"}</span>`
    ).join(" ");
    box.innerHTML = `
      <div class="card-header"><h3>Engines</h3></div>
      <div style="display:flex; gap:0.5rem; flex-wrap:wrap; margin-bottom:1.25rem;">${enginesHtml}</div>
      <div class="card-header"><h3>Mappen</h3></div>
      <div class="file-list">
        <div class="file-item"><span><strong>samples/</strong></span><code>${escapeHtml(st.samples_dir)}</code></div>
        <div class="file-item">
          <span><strong>output/</strong></span>
          <div style="display:flex; gap:0.5rem; align-items:center; flex-wrap:wrap;">
            <code>${escapeHtml(st.output_dir)}</code>
            ${window.pywebview?.api?.open_output_folder ? '<button class="btn btn-secondary btn-sm" onclick="window.pywebview.api.open_output_folder()">Open map</button>' : ""}
          </div>
        </div>
        ${(st.local_ips || []).map(ip => `<div class="file-item"><span><strong>LAN</strong></span><code>http://${escapeHtml(ip)}:${location.port || 8000}</code></div>`).join("")}
      </div>
    `;
  } catch {
    box.innerHTML = '<div class="muted">Status kon niet geladen worden.</div>';
  }
}

/* --- Utilities --- */
function formatBytes(b) {
  if (b < 1024) return b + " B";
  if (b < 1024 * 1024) return (b / 1024).toFixed(1) + " KB";
  return (b / (1024 * 1024)).toFixed(1) + " MB";
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function escapeJs(s) {
  return String(s).replace(/\\/g, "\\\\").replace(/'/g, "\\'");
}

/* --- Desktop App Download Bridge (pywebview Opslaan als) --- */
document.addEventListener("click", async e => {
  const link = e.target.closest("a[download]");
  if (!link) return;
  const href = link.getAttribute("href");
  if (!href || href === "#" || !window.pywebview?.api?.save_file) return;
  e.preventDefault();
  try {
    const suggested = link.getAttribute("download") || "";
    const res = await window.pywebview.api.save_file(href, suggested);
    if (res?.saved && res?.path) {
      showToast(`Opgeslagen: ${res.path}`);
    } else if (res?.error) {
      showToast(res.error);
    }
  } catch {
    showToast("Opslaan mislukt");
  }
});

/* --- Boot --- */
loadInstrumentsCatalog();
loadRecentList();
