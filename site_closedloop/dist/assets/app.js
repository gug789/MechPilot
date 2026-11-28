const $ = (id) => document.getElementById(id);
const fmt = (value, digits = 3) => Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : "—";
const text = (id, value) => { $(id).textContent = value; };
const pct = (value, digits = 3) => `${fmt(Number(value) * 100, digits)}%`;
const make = (tag, className, value) => {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (value !== undefined) el.textContent = value;
  return el;
};

const stageNames = {
  parse: "规则解析", model: "参数化建模", judge: "判定 / 调参", regate: "最终复查",
  simulate: "自研 Hex8 FEM", export: "导出证据包",
};
const verdictNames = {
  strength: ["强度安全系数", "≥"],
  stiffness: ["最大挠度", "≤"],
  mass: ["质量", "≤"],
};

function renderParams(params) {
  const host = $("final-params");
  host.replaceChildren();
  Object.entries(params).filter(([key]) => key !== "P").forEach(([key, value]) => {
    const chip = make("span", "param-chip");
    chip.append(document.createTextNode(`${key} `));
    chip.append(make("b", "", `${fmt(value, 2)}${key === "fillet_r" ? " mm" : ""}`));
    host.append(chip);
  });
}

function renderVerdicts(verdicts) {
  const host = $("verdicts");
  host.replaceChildren();
  verdicts.forEach(([key, ok, value, limit]) => {
    const [name, relation] = verdictNames[key] || [key, ""];
    const row = make("div", "verdict-row");
    const label = make("div", "name", name);
    label.append(make("small", "", `${relation} ${fmt(limit, 4)}${key === "mass" ? " kg" : key === "stiffness" ? " mm" : ""}`));
    row.append(label, make("span", "value", fmt(value, key === "strength" ? 4 : 4)), make("span", "status-badge", ok ? "PASS" : "FAIL"));
    if (!ok) row.lastChild.classList.add("danger");
    host.append(row);
  });
}

function renderTimeline(raw) {
  const host = $("timeline");
  host.replaceChildren();
  raw.split(/\r?\n/).filter((line) => line.trim()).forEach((line) => {
    const row = JSON.parse(line);
    const cls = row.status === "REPAIR" ? "repair" : row.status === "FAIL" ? "fail" : "";
    const item = make("div", `timeline-row ${cls}`);
    item.append(make("span", "timeline-dot"));
    const stage = make("div", "timeline-stage", stageNames[row.stage] || row.stage);
    stage.append(make("small", "", `#${row.attempt}`));
    item.append(stage, make("div", "timeline-detail", row.detail));
    const state = make("div", "timeline-state", `${row.status}${row.action ? ` · ${row.action}` : ""}`);
    item.append(state);
    host.append(item);
  });
}

function renderTune(history) {
  const host = $("tune-track");
  host.replaceChildren();
  const maxMass = Math.max(...history.map((item) => item.mass_kg), 0.001);
  history.forEach((item) => {
    const row = make("div", `tune-step ${item.all_pass ? "pass" : ""}`);
    row.append(make("span", "iter", `#${item.iter}`));
    const bar = make("span", "bar");
    bar.style.width = `${Math.max(14, item.mass_kg / maxMass * 100)}%`;
    row.append(bar);
    const value = make("span", "val", `t=${fmt(item.params.t, 2)} mm`);
    value.append(make("small", "", `${item.mass_kg.toFixed(4)} kg · ${item.all_pass ? "PASS" : "FAIL"}`));
    row.append(value);
    host.append(row);
  });
}

function renderCross(manifest) {
  const fem = manifest.fem;
  text("kernel-delta", `${fmt(fem.delta_fem, 6)} mm`);
  text("kernel-ana", fmt(fem.delta_ana, 6));
  text("kernel-dev", `偏差 ${pct(fem.dev)}`);
}

function renderLimitations(limitations) {
  const host = $("limitations");
  host.replaceChildren();
  limitations.forEach((item) => {
    const box = make("div", "limit-item");
    box.append(make("strong", "", item.level), make("p", "", item.reason), make("small", "", `${item.evidence} · ${item.mitigation}`));
    host.append(box);
  });
}

const fileMeta = [
  ["part.step", "STEP", "实体模型"], ["part.stl", "STL", "网格模型"],
  ["part.dxf", "DXF", "2D 轮廓"], ["roundtrip.dxf", "DXF", "往返验证"],
  ["selftest.txt", "TXT", "Python 内核自测"], ["part.json", "JSON", "参数侧车"],
];

function renderDownloads(manifest) {
  const host = $("download-grid");
  host.replaceChildren();
  fileMeta.forEach(([name, ext, label]) => {
    const href = `artifacts/${name}`;
    const info = manifest.files[name] || {};
    const card = make("a", "download-card");
    card.href = href;
    card.download = name;
    card.append(make("span", "file-icon", ext));
    const body = make("div", "download-info");
    body.append(make("strong", "", name), make("span", "", `${label}${info.bytes ? ` · ${info.bytes} B` : ""}`));
    body.append(make("small", "", info.sha256 ? `sha256 ${info.sha256.slice(0, 16)}…` : "原始证据文件"));
    card.append(body, make("span", "download-arrow", "↓"));
    host.append(card);
  });
}

function renderSelftest(raw) {
  const host = $("selftest-rows");
  host.replaceChildren();
  let pass = 0;
  let fail = 0;
  const lines = raw.split(/\r?\n/);
  const header = lines.find((line) => line.includes("Phase") && line.includes("Result") && line.includes("Detail"));
  const resultCol = header ? header.indexOf("Result") : -1;
  const detailCol = header ? header.indexOf("Detail", resultCol) : -1;
  lines.forEach((line) => {
    if (!line.trim() || resultCol < 0 || detailCol < 0 || line.length < detailCol) return;
    const left = line.slice(0, resultCol).trim();
    const result = line.slice(resultCol, detailCol).trim();
    const detail = line.slice(detailCol).trim();
    if (!["PASS", "FAIL", "INFO"].includes(result)) return;
    const wide = left.split(/\s{2,}/);
    let phase, caseName;
    if (wide.length >= 2) {
      phase = wide[0];
      caseName = wide.slice(1).join("  ");
    } else {
      const words = left.split(/\s+/);
      phase = words.slice(0, 2).join(" ");
      caseName = words.slice(2).join(" ");
    }
    if (result === "PASS") pass += 1;
    if (result === "FAIL") fail += 1;
    const row = document.createElement("tr");
    [phase, caseName, result, detail].forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index === 2) cell.style.color = value === "PASS" ? "var(--mint)" : value === "FAIL" ? "var(--red)" : "var(--muted)";
      row.append(cell);
    });
    host.append(row);
  });
  const score = `${pass}/${pass + fail}`;
  text("selftest-score", score);
  text("metric-selftest", score);
  text("selftest-state", fail ? "FAIL" : "PASS");
  $("selftest-score").style.color = fail ? "var(--red)" : "var(--mint)";
}

function renderManifest(manifest) {
  text("run-id", manifest.tag);
  text("run-status", manifest.status);
  $("run-status").classList.toggle("danger", manifest.status !== "PASS");
  renderParams(manifest.params);
  renderVerdicts(manifest.verdicts);
  renderTune(manifest.tune_history);
  renderCross(manifest);
  renderLimitations(manifest.limitations);
  renderDownloads(manifest);
}

async function loadEvidence() {
  const artifactUrl = (name) => new URL(`artifacts/${name}`, document.baseURI).href;
  try {
    const [manifestRes, logRes, testRes] = await Promise.all([
      fetch(artifactUrl("manifest.json"), { cache: "no-store" }),
      fetch(artifactUrl("loop_log.jsonl"), { cache: "no-store" }),
      fetch(artifactUrl("selftest.txt"), { cache: "no-store" }),
    ]);
    if (!manifestRes.ok || !logRes.ok || !testRes.ok) throw new Error("证据文件读取失败");
    const [manifest, log, test] = await Promise.all([manifestRes.json(), logRes.text(), testRes.text()]);
    renderManifest(manifest);
    renderTimeline(log);
    renderSelftest(test);
  } catch (error) {
    text("run-status", "EVIDENCE LOAD ERROR");
    $("run-status").classList.add("danger");
    console.error(error);
  }
}

document.querySelectorAll(".tab").forEach((button) => {
  button.addEventListener("click", () => {
    const target = button.dataset.tab;
    document.querySelectorAll(".tab").forEach((tab) => {
      const active = tab === button;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", String(active));
    });
    $("demo-panel").hidden = target !== "demo";
    $("fail-panel").hidden = target !== "fail";
  });
});

$("copy-cmd").addEventListener("click", async () => {
  const button = $("copy-cmd");
  try {
    await navigator.clipboard.writeText($("run-commands").textContent.trim());
    button.textContent = "已复制";
  } catch {
    button.textContent = "请手动复制";
  }
  setTimeout(() => { button.textContent = "复制"; }, 1800);
});

loadEvidence();
