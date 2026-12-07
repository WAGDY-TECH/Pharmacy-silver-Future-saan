"use strict";
const $ = (s, r = document) => r.querySelector(s);
const STATUS = { OK: "مقبول", WARN: "تنبيه", FAIL: "مخالفة" };
let SCHEMA = [], DEFAULTS = {}, CFG = {}, RUN = null, FILE = null;

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x, d = 2) => (x == null || isNaN(x)) ? "" : Number(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });

// ---------- المعاملات ----------
async function init() {
  const r = await fetch("/api/defaults");
  const j = await r.json();
  SCHEMA = j.schema; DEFAULTS = j.config;
  CFG = JSON.parse(JSON.stringify(DEFAULTS));
  try { const saved = localStorage.getItem("drainage-cfg"); if (saved) CFG = mergeCfg(JSON.parse(saved)); } catch (e) {}
  renderCfg();
  updateBanner();
}

function mergeCfg(user) {
  const out = JSON.parse(JSON.stringify(DEFAULTS));
  for (const g in out) if (user && user[g]) for (const k in out[g]) if (k in user[g]) out[g][k] = user[g][k];
  return out;
}

function persist() { try { localStorage.setItem("drainage-cfg", JSON.stringify(CFG)); } catch (e) {} }

function fieldHtml(g, f) {
  const id = `f-${g.id}-${f.key}`;
  const val = CFG[g.id][f.key];
  const help = f.help ? `<span class="help">${esc(f.help)}</span>` : "";
  const unit = f.unit ? ` <span class="unit">(${esc(f.unit)})</span>` : "";
  if (f.type === "bool")
    return `<label class="row-check wide" for="${id}"><input type="checkbox" id="${id}" data-g="${g.id}" data-k="${f.key}" ${val ? "checked" : ""}><span>${esc(f.label)}${help ? "<br>" + help : ""}</span></label>`;
  if (f.type === "select")
    return `<label for="${id}">${esc(f.label)}<select id="${id}" data-g="${g.id}" data-k="${f.key}">${f.options.map(o => `<option value="${esc(o.value)}" ${o.value === val ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select>${help}</label>`;
  if (f.type === "textarea")
    return `<label class="wide" for="${id}">${esc(f.label)}<textarea id="${id}" data-g="${g.id}" data-k="${f.key}" ${/idf|csv/i.test(f.key) ? 'dir="ltr" style="text-align:left"' : ""}>${esc(val)}</textarea>${help}</label>`;
  if (f.type === "text")
    return `<label for="${id}">${esc(f.label)}<input type="text" id="${id}" data-g="${g.id}" data-k="${f.key}" value="${esc(val)}">${help}</label>`;
  const step = f.step ? `step="${f.step}"` : 'step="any"';
  const lo = f.min != null ? `min="${f.min}"` : "", hi = f.max != null ? `max="${f.max}"` : "";
  return `<label for="${id}">${esc(f.label)}${unit}<input type="number" inputmode="decimal" dir="ltr" style="text-align:right" id="${id}" data-g="${g.id}" data-k="${f.key}" data-num="${f.type}" ${step} ${lo} ${hi} value="${esc(val)}">${help}</label>`;
}

function renderCfg() {
  $("#cfg").innerHTML = SCHEMA.map((g, i) => `
    <details class="grp" ${i < 3 ? "open" : ""}>
      <summary>${esc(g.title)}</summary>
      <div class="grp-body">${g.note ? `<p class="grp-note">${esc(g.note)}</p>` : ""}${g.fields.map(f => fieldHtml(g, f)).join("")}</div>
    </details>`).join("");
}

$("#cfg").addEventListener("input", onCfgChange);
$("#cfg").addEventListener("change", onCfgChange);
function onCfgChange(e) {
  const t = e.target, g = t.dataset.g, k = t.dataset.k;
  if (!g) return;
  if (t.type === "checkbox") CFG[g][k] = t.checked;
  else if (t.dataset.num) CFG[g][k] = t.value;   // يُتحقق منه في الخادم (يقبل الأرقام العربية)
  else CFG[g][k] = t.value;
  persist();
  if (g === "meta") updateBanner();
}

function updateBanner() {
  const b = $("#banner");
  if (CFG.meta.reviewed) { b.className = "banner ok"; b.textContent = `معاملات التصميم مُراجَعة${CFG.meta.reviewed_by ? " — " + CFG.meta.reviewed_by : ""}. تبقى النتائج حسابية أولية تخضع لاعتماد المهندس المرخّص.`; }
  else { b.className = "banner bad"; b.textContent = "المعاملات الحالية افتراضية تمهيدية وغير معتمدة. راجعها من مصادرها الرسمية قبل الاعتماد على أي نتيجة."; }
}

$("#reset-cfg").onclick = () => { if (confirm("استعادة كل المعاملات إلى القيم الافتراضية؟")) { CFG = JSON.parse(JSON.stringify(DEFAULTS)); persist(); renderCfg(); updateBanner(); } };
$("#save-cfg").onclick = () => {
  const blob = new Blob([JSON.stringify(CFG, null, 2)], { type: "application/json" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob);
  a.download = (CFG.meta.profile_name || "drainage-config").replace(/[^\w؀-ۿ\- ]/g, "") + ".json"; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
};
$("#load-cfg").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try { CFG = mergeCfg(JSON.parse(await f.text())); persist(); renderCfg(); updateBanner(); }
  catch (err) { showErrors([{ level: "error", message: "ملف المعاملات غير صالح (يجب أن يكون JSON محفوظًا من هذه الأداة)." }]); }
  e.target.value = "";
};

// ---------- التشغيل ----------
$("#file").onchange = e => {
  FILE = e.target.files[0] || null;
  $("#file-name").textContent = FILE ? FILE.name : "لم يُختر ملف";
};

function showErrors(list, title = "تعذّر إكمال التصميم") {
  const box = $("#errors");
  if (!list || !list.length) { box.hidden = true; return; }
  box.hidden = false;
  box.innerHTML = `<b>${esc(title)}</b><ul>${list.map(i => {
    const loc = i.sheet ? `[${esc(i.sheet)}${i.row ? " — صف " + i.row : ""}] ` : "";
    return `<li>${loc}${esc(i.message)}</li>`;
  }).join("")}</ul>`;
  box.scrollIntoView({ block: "nearest" });
}

$("#run").onclick = async () => {
  showErrors([]);
  if (!FILE) { showErrors([{ message: "اختر ملف Excel أولًا (أو نزّل المثال الجاهز)." }], "ينقص شيء قبل التشغيل"); return; }
  const btn = $("#run"); btn.disabled = true; $("#run-status").textContent = "جارٍ الحساب…";
  const fd = new FormData();
  fd.append("file", FILE);
  fd.append("config", JSON.stringify(CFG));
  fd.append("project", JSON.stringify({ name: $("#p-name").value, office: $("#p-office").value, designer: $("#p-designer").value }));
  try {
    const r = await fetch("/api/analyze", { method: "POST", body: fd });
    const j = await r.json();
    if (!j.ok) {
      const titles = { input: "في ملف Excel ما يحتاج تصحيحًا", config: "في المعاملات ما يحتاج تصحيحًا", design: "تعذّر تصميم الشبكة" };
      showErrors(j.errors, titles[j.stage] || "تعذّر إكمال التصميم");
      $("#run-status").textContent = "";
    } else { RUN = j; renderResults(j); $("#run-status").textContent = "تم."; }
  } catch (err) {
    showErrors([{ message: "تعذّر الاتصال بالخادم. تأكد أنه يعمل ثم أعد المحاولة." }]);
    $("#run-status").textContent = "";
  } finally { btn.disabled = false; }
};

// ---------- النتائج ----------
function renderResults(j) {
  const d = j.design, s = d.summary;
  $("#results").hidden = false;
  $("#summary").innerHTML = [
    ["الخطوط", s.pipes, ""], ["الغرف", s.nodes, ""], ["إجمالي الأطوال (م)", fmt(s.total_length, 1), ""],
    ["المساحة (هكتار)", fmt(s.total_area, 2), ""], ["تصريف المصب (ل/ث)", fmt(s.outfall_q_ls, 0), ""],
    ["مقبول", s.ok, "ok"], ["تنبيه", s.warn, "warn"], ["مخالفة", s.fail, "fail"],
  ].map(([l, v, c]) => `<div class="stat ${c}"><b>${v}</b><span>${l}</span></div>`).join("");
  $("#dl-pdf").href = `/api/run/${j.run_id}/report.pdf`;
  $("#dl-boq").href = `/api/run/${j.run_id}/boq.xlsx`;

  const all = [...d.issues, ...(j.input_warnings || [])];
  $("#issues").innerHTML = all.length
    ? `<div class="issues"><b>الملاحظات (${all.length})</b><ul>${all.map(i => `<li class="${i.level}">${i.pipe || i.node ? `<bdi>${esc(i.pipe || i.node)}</bdi>: ` : ""}${esc(i.message)}</li>`).join("")}</ul></div>`
    : `<p class="muted">لا توجد ملاحظات: كل الخطوط والغرف ضمن الحدود المُدخلة.</p>`;
  renderPipes(); renderNodes(); renderQty();
  $("#results").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

function renderPipes() {
  const only = $("#only-bad").checked;
  const rows = RUN.design.pipes.filter(p => !only || p.status !== "OK");
  const H = ["الخط", "من", "إلى", "الطول (م)", "مساحة تراكمية (هكتار)", "C", "زمن التركيز (د)", "الشدة (مم/س)", "التصريف (ل/ث)", "القطر (مم)", "الميل (‰)", "السعة الممتلئة (ل/ث)", "السرعة (م/ث)", "d/D", "قاع أعلى", "قاع أسفل", "غطاء أعلى", "غطاء أسفل", "الحالة", "الملاحظات"];
  $("#tab-pipes").innerHTML = `<div class="tblwrap"><table><thead><tr>${H.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(p => `
    <tr class="s-${p.status.toLowerCase()}"><td><bdi>${esc(p.id)}</bdi></td><td><bdi>${esc(p.frm)}</bdi></td><td><bdi>${esc(p.to)}</bdi></td>
    <td>${fmt(p.length, 1)}</td><td>${fmt(p.area_cum)}</td><td>${fmt(p.c_weighted)}</td><td>${fmt(p.tc_min, 1)}</td><td>${fmt(p.intensity, 1)}</td>
    <td>${fmt(p.q_ls, 0)}</td><td>${p.dn_mm}</td><td>${fmt(p.slope_permille)}</td><td>${fmt(p.qfull_ls, 0)}</td><td>${fmt(p.v)}</td><td>${fmt(p.fill_ratio)}</td>
    <td>${fmt(p.inv_up)}</td><td>${fmt(p.inv_down)}</td><td>${fmt(p.cover_up)}</td><td>${fmt(p.cover_down)}</td>
    <td><span class="chip ${p.status}">${STATUS[p.status]}</span></td><td class="t">${p.issues.map(i => esc(i.message)).join("<br>")}</td></tr>`).join("")}
    </tbody></table></div>${rows.length ? "" : '<p class="muted">لا توجد خطوط بها ملاحظات.</p>'}`;
}
$("#only-bad").onchange = renderPipes;

function renderNodes() {
  const mh = Object.fromEntries(RUN.quantities.per_manhole.map(m => [m.id, m]));
  const H = ["الغرفة", "النوع", "منسوب الأرض (م)", "أخفض قاع (م)", "العمق (م)", "أكبر قطر (مم)", "قطر الغرفة (م)", "فئة العمق"];
  $("#tab-nodes").innerHTML = `<div class="tblwrap"><table><thead><tr>${H.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${RUN.design.nodes.map(n => `
    <tr class="${n.status === "WARN" ? "s-warn" : ""}"><td><bdi>${esc(n.id)}</bdi></td><td>${n.kind}</td><td>${fmt(n.ground)}</td><td>${fmt(n.lowest_invert)}</td><td>${fmt(n.depth)}</td><td>${n.max_dn}</td><td>${fmt(mh[n.id].dia_m, 1)}</td><td>${esc(mh[n.id].depth_class)}</td></tr>`).join("")}
    </tbody></table></div>`;
}

function renderQty() {
  const q = RUN.quantities;
  const t = (head, rows) => `<div class="tblwrap"><table><thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td${i === 0 ? ' class="t"' : ""}>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  $("#tab-qty").innerHTML =
    `<h3 class="qh">الحفر</h3>` + t(["فئة العمق", "الخطوط (م³)", "الغرف (م³)", "الإجمالي (م³)"],
      q.excavation.classes.filter(c => c.total_m3 > 0).map(c => [esc(c.label), fmt(c.lines_m3, 1), fmt(c.manholes_m3, 1), fmt(c.total_m3, 1)])
        .concat([["<b>الإجمالي</b>", fmt(q.excavation.lines_m3, 1), fmt(q.excavation.manholes_m3, 1), `<b>${fmt(q.excavation.total_m3, 1)}</b>`]])) +
    `<h3 class="qh">الفرشة والردم</h3>` + t(["البند", "الحجم (م³)"], [["فرشة وردم مختار حول المواسير", fmt(q.bedding_m3, 1)], ["ردم من ناتج الحفر", fmt(q.backfill_m3, 1)], ["ناتج حفر فائض (تقريبي)", fmt(q.surplus_m3, 1)]]) +
    `<h3 class="qh">المواسير</h3>` + t(["المادة", "القطر (مم)", "عدد الخطوط", "الطول (م)"],
      q.pipes.map(p => [esc(p.material), p.dn_mm, p.count, fmt(p.length, 1)]).concat([["<b>الإجمالي</b>", "", "", `<b>${fmt(q.pipes_total_length, 1)}</b>`]])) +
    `<h3 class="qh">غرف التفتيش</h3>` + t(["قطر الغرفة (م)", "فئة العمق", "العدد"], q.manhole_groups.map(g => [fmt(g.dia_m, 1), esc(g.depth_class), g.count]));
}

document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => {
  document.querySelectorAll(".tabs button").forEach(x => x.setAttribute("aria-selected", x === b));
  document.querySelectorAll(".tabpane").forEach(p => p.hidden = p.id !== "tab-" + b.dataset.tab);
});

init();
