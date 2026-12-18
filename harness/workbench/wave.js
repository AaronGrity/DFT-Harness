// The separate waveform view never donates evidence to a project or a release.
function wave() {
  return state.waveData || (!state.imported ? demoWaves[state.waveKey] : null);
}
function referenceRows(c) {
  if (!c.ref) return [];
  return c.reference || embedded.waves?.good || [];
}
function levelAt(points, t) {
  let val = "?";
  for (const [at, value] of points) {
    if (at > t) break;
    val = value.toUpperCase();
  }
  return val;
}
function waveformGeometry(c) {
  const [lo, hi] = c.window_ps || [15, 350];
  const left = 171,
    right = 915,
    width = 940,
    top = 49,
    step = c.rows.length === 1 ? 84 : 38;
  const height = top + c.rows.length * step + 18;
  return {
    lo,
    hi,
    left,
    right,
    width,
    top,
    step,
    height,
    x: (t) => left + (right - left) * ((t - lo) / (hi - lo)),
  };
}
function signalWave(points, y, g, ref) {
  if (!points) return "";
  const { hi, x, step } = g;
  const amp = step > 40 ? 17 : 9;
  let out = "",
    prev = null;
  for (const [j, [time, value]] of points.entries()) {
    const x1 = x(time),
      x2 = x(points[j + 1]?.[0] ?? hi);
    const pos = y + (value === "1" ? -amp : value === "0" ? amp : 0);
    const unknown = /[xz]/i.test(value);
    if (unknown && !ref) out += rect(x1, y - amp, x2 - x1, 2 * amp, "unknownZone", 0);
    const d = (prev === null ? `M${x1} ${pos}` : `M${x1} ${prev}V${pos}`) + `H${x2}`;
    out += line(d, ref ? "refTrace" : unknown ? "unknownTrace" : "liveTrace");
    if (unknown && !ref && x2 - x1 > 20) out += label((x1 + x2) / 2, y - 3, value.toUpperCase(), "waveUnknown");
    prev = pos;
  }
  return out;
}
function wavePlot(c) {
  const g = waveformGeometry(c),
    { left, right, width, top, height, step, lo, hi, x } = g;
  const reference = referenceRows(c);
  const ticks = [];
  const rough = (hi - lo) / 7,
    dec = 10 ** Math.floor(Math.log10(rough));
  const interval = Math.max(1, [1, 2, 5, 10].find((n) => n * dec >= rough) * dec || 1);
  for (let t = Math.ceil(lo / interval) * interval; t <= hi && ticks.length < 14; t += interval) ticks.push(t);
  const grid = ticks
    .map((t) => line(`M${x(t)} 36V${height - 13}`, "waveGrid") + label(x(t), 27, t, "waveTick"))
    .join("");
  const rows = c.rows
    .map(([alias, name, points], i) => {
      const y = top + i * step + step / 2;
      const ref = reference.find((r) => r[1] === name);
      return `<g><title>${esc(alias)} · ${esc(name)}</title>
   ${line(`M8 ${y + step / 2}H${width - 9}`, "rowLine")}
   ${label(14, y + 5, clip(name, 13), "signal", "start")}
   <text id="level-${i}" class="waveLevel" x="138" y="${y + 5}" text-anchor="middle"></text>
   ${signalWave(points, y, g, false)}${ref && state.reference ? signalWave(ref[2], y - 3, g, true) : ""}</g>`;
    })
    .join("");
  return `<div class="wavePan"><svg id="waveplot" viewBox="0 0 ${width} ${height}" role="img" aria-label="失败和参考信号，点击移动游标，时间单位为皮秒">
 ${label(14, 27, "信号", "waveTick", "start")}${label(138, 27, "值", "waveTick")}
 ${line(`M${left} 36V${height - 13}M8 40H${width - 10}`, "waveGrid")}${grid}${rows}
 <g id="waveCursor"><line y1="34" y2="${height - 9}" class="cursorLine"/><path d="M-5 33H5L0 42Z" class="cursorTip"/></g></svg></div>
 <div class="scrub"><output id="waveState" for="cursor"></output>
 <input type="range" id="cursor" min="${lo}" max="${hi}" step="1" value="${state.cursor}" aria-label="游标位置，单位 ps">
 <span>${lo} – ${hi} ps</span></div>`;
}
function moveCursor(n) {
  const c = wave();
  if (!c || !Number.isFinite(n)) return;
  const { lo, hi, x } = waveformGeometry(c);
  const t = (state.cursor = Math.max(lo, Math.min(hi, Math.round(n))));
  byId("waveCursor").setAttribute("transform", `translate(${x(t)},0)`);
  byId("cursor").value = String(t);
  byId("waveState").textContent = t + " ps";
  const reference = referenceRows(c);
  const summary = [];
  for (const [i, [name, key, points]] of c.rows.entries()) {
    const val = levelAt(points, t),
      ref = reference.find((r) => r[1] === key);
    const cmp = ref && state.reference ? levelAt(ref[2], t) : null;
    const value = byId("level-" + i);
    value.textContent = cmp !== null && cmp !== val ? val + " / " + cmp : val;
    value.classList.toggle("diff", cmp !== null && cmp !== val);
    if (cmp !== null && cmp !== val) summary.push(key + " " + val + " / " + cmp);
  }
  byId("cursorDiff").textContent = summary.length
    ? "此处差异　" + summary.join("　")
    : c.ref && state.reference
      ? "此处显示的电平一致"
      : "仅显示本次电平";
  for (const b of $$("[data-time]"))
    b.setAttribute("aria-pressed", Number(b.dataset.time) === t ? "true" : "false");
}
function bindWave() {
  if (!wave()) return;
  moveCursor(state.cursor);
  const svg = byId("waveplot");
  svg.addEventListener("click", (e) => {
    const { lo, hi, width, left, right } = waveformGeometry(wave());
    const bounds = svg.getBoundingClientRect();
    const pos = ((e.clientX - bounds.left) * width) / bounds.width;
    if (pos >= left - 3) moveCursor(lo + ((hi - lo) * (pos - left)) / (right - left));
  });
}
function timeLink(t, txt = "") {
  if (t == null) return '<span class="muted">未确定</span>';
  return `<button data-time="${t}" class="timeLink">${esc(txt)}${t} ps</button>`;
}
function waveInspect(c) {
  if (c.kind) return otherInspection(c);
  const f = c.first;
  return `<aside class="panel inspector waveInfo"><div class="eyebrow">${icon("trace", 18)} 首次错配 <span>${esc(c.timing?.corner || "未标角")}</span></div>
 <h2 class="mono">${esc(f.point)}　${timeLink(f.time_ps)}</h2>
 <div class="readout"><span>图样 <b>${f.pattern}</b></span><span>周期 <b>${f.cycle}</b></span><span>期望 <b>${esc(f.expected)}</b></span><span>实测 <b class="failText">${esc(f.actual)}</b></span></div>
 <p class="lede">比较点首次分歧　${timeLink(c.first_divergence_ps)}</p>
 <div class="actionBody"><h3>候选解释 · ${c.hypotheses.length}</h3>
 ${c.hypotheses
   .map(
     (
       h,
     ) => `<div class="hypothesis"><h4>${esc(h.id)}　${esc(h.path)} ${timeLink(h.at_ps)}</h4><p>${esc(h.check)}</p>
 <p class="muted">${esc(h.falsify)}</p></div>`,
   )
   .join("")}
 ${(c.timing?.violations || []).map((v) => `<p class="warning">${esc(v.path)} · ${esc(v.check)} 实测 ${v.observed_ps} ps，要求 ${v.required_ps} ps。</p>`).join("")}
 ${c.captures.length ? `<h3>从输出回溯采样沿</h3><div class="captureList">${c.captures.map((v) => `<button data-time="${v.edge_ps}"><span>${esc(v.cell)}</span><span>${esc(v.selected)} → Q</span><strong>${v.edge_ps} ps</strong>${icon("next", 15)}</button>`).join("")}</div>` : ""}
 ${c.recheck?.status === "POINT_MATCHES" ? '<p class="finding">独立重跑该比较点吻合。原始错配仍保留，其他图样需继续核对。</p>' : ""}
 <div class="noticeSmall">${icon("alert", 16)}<span>候选解释需用同一设计、模式、图样与时间基准复验。单个比较点不能证明全流程通过。</span></div></div></aside>`;
}
function waveView() {
  const c = wave(),
    ext = state.waveData !== null;
  const actions = `<div class="waveActions">
 ${ext ? '<button class="flat" id="waveClear">清除波形</button>' : ""}
 <input hidden id="waveFile" type="file" accept=".json,application/json">
 <button id="waveOpen" class="flat">${icon("import")} 导入波形分析</button></div>`;
  const instructions = `<div class="waveGuide"><h3>查看本地波形</h3>
 <p>在配套 Python 3.10 或 3.11 环境运行诊断命令，保存标准输出的 JSON。按文件类型显示控制窗口或目标信号与可用参考电平，最多每路 4096 个时间点。原始 VCD 或 FST 请先在本机分析。</p>
 <h3>DRC 控制窗口</h3>
 <pre>python3.11 -IB dft.pyz debug "$LOG" --case "$CASE" --netlist "$NETLIST" --wave "$WAVE" --backend wellen</pre>
 <h3>X 传播</h3>${stepCommand("xtrace")}
 <h3>图样首错</h3>${stepCommand("pattern")}<p class="micro">按调查清单补充 --sdf 和 --reference。可用 --backend wellen 选择单读取器。将标准输出写入新的本地文件。</p></div>`;
  const header = `<div class="sectionIntro"><div><h1>波形调试</h1><p>${ext ? "外部分析 · 未核验原始资料，未与当前项目绑定。" : c ? "合成实验 · 独立于工程快照，点击波形或时间值移动游标。" : "当前快照未附波形。请导入本地诊断结果。"}</p></div>${actions}</div>`;
  if (!c) return header + `<section class="panel emptyWave">${instructions}</section>`;
  const example = ext
    ? `<b class="fileTitle">${esc(c.title)}</b>`
    : `<label class="selectLine">实验<select id="wavecase" aria-label="波形实验">${waveOptions()}</select></label>`;
  return (
    header +
    `<div class="boardLayout"><div class="left"><section class="panel waveform">
 <div class="panelTitle">${example}<label class="check"><input id="reference" type="checkbox" ${state.reference && c.ref ? "checked" : ""} ${!c.ref ? "disabled" : ""}>${c.ref ? "叠加参考" : "无匹配参考"}</label></div>
 <div class="waveBox">${wavePlot(c)}</div>
 <div class="traceLegend"><span>实线　实测</span>${c.ref && state.reference ? "<span>虚线　参考</span>" : ""}<span class="mono" id="cursorDiff" aria-live="polite"></span></div>
 <p class="waveCaption">${esc(c.summary)}</p></section>
 <details class="panel howWave"><summary>如何导入本地诊断结果 ${icon("next")}</summary>${instructions}</details></div>
 ${waveInspect(c)}</div>`
  );
}

// Whitelist the fields needed to draw a single observed signal. A local file may
// be a simulation, a synthetic replay or a hand-edited report.
function parseWave(raw) {
  function requireValue(ok) {
    if (!ok) throw Error("not a waveform result");
  }
  const int = (n) => Number.isSafeInteger(n) && n >= 0;
  const bit = (x) => typeof x === "string" && /^[01xz]$/i.test(x);
  const ctrl = raw?.investigation?.window;
  const range = ctrl ? ctrl.window_ps : raw?.window_ps;
  requireValue(Array.isArray(range) && range.length === 2);
  const [lo, hi] = range,
    first = raw.first;
  const inWindow = (t) => int(t) && t >= lo && t <= hi;
  requireValue(int(lo) && int(hi) && lo < hi && hi < 1e15);
  const points = (p) =>
    Array.isArray(p) &&
    p.length > 0 &&
    p.length <= 4096 &&
    p.every(
      (a, i) =>
        Array.isArray(a) && a.length === 2 && inWindow(a[0]) && bit(a[1]) && (i ? p[i - 1][0] < a[0] : a[0] === lo),
    );
  if (ctrl) return parseControl(ctrl, points, inWindow, requireValue);
  if (raw.observation !== "CANDIDATES") return parseXCase(raw, points, inWindow, requireValue);
  requireValue(
    plain(raw.target, 512) &&
      plain(first?.point, 512) &&
      int(first.pattern) &&
      int(first.cycle) &&
      inWindow(first.time_ps) &&
      bit(first.actual) &&
      bit(first.expected),
  );
  const ref = raw.reference_levels_ps != null;
  requireValue(
    points(raw.target_levels_ps) &&
      (!ref || points(raw.reference_levels_ps)) &&
      (raw.first_divergence_ps == null || (ref && inWindow(raw.first_divergence_ps))),
  );
  const measured = levelAt(raw.target_levels_ps, first.time_ps);
  requireValue(measured === first.actual.toUpperCase() && measured !== first.expected.toUpperCase());
  if (ref) {
    requireValue(levelAt(raw.reference_levels_ps, first.time_ps) === first.expected.toUpperCase());
    const times = new Set([...raw.target_levels_ps, ...raw.reference_levels_ps].map((r) => r[0]));
    const firstMismatch = [...times]
      .sort((a, b) => a - b)
      .find((t) => levelAt(raw.target_levels_ps, t) !== levelAt(raw.reference_levels_ps, t));
    if (raw.first_divergence_ps != null) requireValue(raw.first_divergence_ps === firstMismatch);
  }
  const { hypotheses, captures } = raw;
  requireValue(
    Array.isArray(hypotheses) &&
      hypotheses.length <= 128 &&
      hypotheses.every(
        (h) =>
          plain(h.id, 32) &&
          plain(h.path, 512) &&
          inWindow(h.at_ps) &&
          plain(h.check, 1024) &&
          plain(h.falsify, 1024),
      ),
  );
  requireValue(
    Array.isArray(captures) &&
      captures.length <= 512 &&
      captures.every((v) => plain(v.cell, 512) && inWindow(v.edge_ps) && plain(v.selected, 128)),
  );
  const violations = raw.timing?.violations || [];
  requireValue(
    Array.isArray(violations) &&
      violations.length <= 512 &&
      violations.every(
        (v) =>
          plain(v.path, 512) && plain(v.check, 32) && Number.isSafeInteger(v.observed_ps) && int(v.required_ps),
      ),
  );
  const row = (levels) => [["目标信号", raw.target, levels]];
  return {
    title: "外部分析 · " + raw.target,
    summary: "未校验此文件的来源、设计版本或原始波形。请回查诊断清单和读取器结果。",
    first,
    rows: row(raw.target_levels_ps),
    ref,
    reference: ref ? row(raw.reference_levels_ps) : [],
    first_divergence_ps: raw.first_divergence_ps,
    window_ps: [lo, hi],
    hypotheses,
    captures,
    timing: { corner: plain(raw.timing?.corner, 32) ? raw.timing.corner : null, violations },
  };
}
async function importWave(file) {
  const page = byId("waveFile");
  try {
    if (!file || file.size > 8388608) throw Error();
    const parsed = parseWave(JSON.parse(await file.text()));
    if (!page.isConnected) return;
    state.waveData = parsed;
    state.cursor = parsed.focus_ps ?? parsed.first.time_ps;
    state.reference = true;
    draw();
    notice("已载入独立波形。工程快照与复核单不变。");
  } catch {
    notice("无法导入波形。请选含控制窗口、X 传播或图样首错的完整诊断 JSON，最大 8 MiB。");
  } finally {
    page.value = "";
  }
}

// Control windows and X episodes have different evidence semantics from a
// pattern comparison. Only windowed signals, never raw netlists, are rendered.
const controlLabels = {
  NO_ACTIVE_PULSE_IN_WINDOW: "窗口内未见有效脉冲",
  SOURCE_PULSE_ONLY_IN_WINDOW: "仅源端出现脉冲",
  CONTROL_PULSE_WITHOUT_Q_TRANSITION: "控制脚出现脉冲，未见 Q 改变",
  CONTROL_PULSE_WITH_Q_TRANSITION: "控制脉冲与 Q 跳变",
  INCONCLUSIVE: "证据不足",
};
const xLabels = {
  NO_X_IN_WINDOW: "窗口内未见 X",
  Z_AT_TARGET: "目标存在高阻",
  SINGLE_CANDIDATE: "单个候选来源",
  MULTIPLE_CANDIDATES: "多个候选来源",
  HIGH_IMPEDANCE_CANDIDATE: "高阻传播候选",
  BOUNDARY_CANDIDATE: "已达声明边界",
  LITERAL_X_CANDIDATE: "常量 X 候选",
};
function parseControl(w, points, inside, check) {
  const signals = { clock: "时钟", source: "源端", control: "控制脚", q: "寄存器 Q" };
  check(plain(w.id) && plain(w.observation) && has(controlLabels, w.observation));
  const rows = Object.entries(signals).map(([k, name]) => {
    const series = w.levels_ps[k];
    check(points(series));
    return [name, k, series];
  });
  const q = w.q_transition_ps ?? null;
  check(q === null || (inside(q) && w.levels_ps.q.slice(1).some(([t]) => t === q)));
  const certain = w.observation !== "INCONCLUSIVE";
  const events = {};
  for (const k of ["source", "control"]) {
    const active = w.active_levels[k];
    check(["0", "1"].includes(active));
    const pairs = w.pulses_ps?.[k] || [];
    check(Array.isArray(pairs) && pairs.length <= 512);
    const series = w.levels_ps[k];
    const actual = series.flatMap(([t, v], i) =>
      v === active && i > 0 && i + 1 < series.length ? [[t, series[i + 1][0]]] : [],
    );
    if (certain) {
      check(
        series.every(([, v]) => v === "0" || v === "1") && series[0][1] !== active && series.at(-1)[1] !== active,
      );
      check(JSON.stringify(actual) === JSON.stringify(pairs));
    }
    events[k] = certain ? actual : [];
  }
  if (certain) {
    const s = events.source[0],
      p = events.control[0];
    check(events.source.length <= 1 && events.control.length <= 1 && (!p || (s && p[0] >= s[0] && p[1] >= s[1])));
    if (p) {
      const changes = w.levels_ps.q.slice(1).filter(([t]) => t >= s[0] && t <= p[1]);
      check(!w.levels_ps.clock.slice(1).some(([t]) => t >= s[0] && t <= p[1]));
      check(q === null ? !changes.length : changes.length === 1 && q === changes[0][0] && q >= p[0] && q < p[1]);
    } else check(q === null);
    const inferred = !s
      ? "NO_ACTIVE_PULSE_IN_WINDOW"
      : !p
        ? "SOURCE_PULSE_ONLY_IN_WINDOW"
        : q === null
          ? "CONTROL_PULSE_WITHOUT_Q_TRANSITION"
          : "CONTROL_PULSE_WITH_Q_TRANSITION";
    check(inferred === w.observation);
  }
  const marker = w.marker?.time_ps;
  return {
    kind: "drc",
    title: "外部控制窗口 · " + w.id,
    summary: "按本地分析记录展示控制窗口。需另核对原始报告、波形、复位极性与延时模型。",
    rows,
    window_ps: w.window_ps,
    ref: false,
    key: w.id,
    observation: w.observation,
    events,
    active: w.active_levels,
    q: certain ? q : null,
    focus_ps: events.control[0]?.[0] ?? events.source[0]?.[0] ?? (inside(marker) ? marker : w.window_ps[0]),
  };
}
function parseXCase(d, points, inside, check) {
  check(plain(d.observation) && has(xLabels, d.observation) && plain(d.target, 512) && points(d.target_levels_ps));
  const ix = d.target_levels_ps.findIndex(([, v]) => v.toUpperCase() === "X");
  check(d.first_observed_x_ps === (ix < 0 ? null : d.target_levels_ps[ix][0]));
  check(d.x_onset_ps === (ix <= 0 ? null : d.first_observed_x_ps));
  check(d.x_end_ps === (ix < 0 ? null : (d.target_levels_ps[ix + 1]?.[0] ?? null)));
  check(
    Array.isArray(d.candidates) &&
      d.candidates.length <= 512 &&
      d.candidates.every(
        (c) =>
          plain(c.path, 512) &&
          plain(c.evidence_id, 48) &&
          plain(c.kind, 128) &&
          plain(c.level, 8) &&
          (c.onset_ps === null || inside(c.onset_ps)),
      ),
  );
  check(Array.isArray(d.opened_by) && d.opened_by.length <= 512 && d.opened_by.every((e) => inside(e.at_ps)));
  check(Array.isArray(d.masked) && d.masked.length <= 4096);
  const none = ["NO_X_IN_WINDOW", "Z_AT_TARGET"].includes(d.observation);
  check(none === ix < 0 && none === (d.candidates.length === 0));
  check(d.candidates.length > 1 === (d.observation === "MULTIPLE_CANDIDATES"));
  return {
    kind: "xtrace",
    ref: false,
    title: "外部 X 分析 · " + d.target,
    summary: "仅绘制目标信号。候选和放行条件取自本地报告，需在原始波形中复查上游驱动。",
    rows: [["目标", d.target, d.target_levels_ps]],
    window_ps: d.window_ps,
    key: d.target,
    observation: d.observation,
    firstX: d.first_observed_x_ps,
    onset: d.x_onset_ps,
    end: d.x_end_ps,
    candidates: d.candidates,
    masked: d.masked.length,
    opened: [...new Set(d.opened_by.map((e) => e.at_ps))],
    focus_ps: d.first_observed_x_ps ?? d.window_ps[0],
  };
}
function syntheticCatalog() {
  if (!embedded.waves) return {};
  const all = { ...embedded.waves.cases };
  for (const group of ["drc", "xtrace"]) {
    for (const [key, item] of Object.entries(embedded.waves[group])) {
      const parsed = parseWave(item.raw);
      all[key] = { ...parsed, rows: item.rows || parsed.rows, title: item.title, summary: item.summary };
    }
  }
  all["drc-overlap"].ref = true;
  all["drc-overlap"].reference = all["drc-control"].rows;
  return all;
}
const demoWaves = syntheticCatalog();
function waveOptions() {
  return [
    ["drc", "DRC 与异步控制"],
    ["xtrace", "X 传播"],
    ["cases", "图样首错与时序"],
  ]
    .map(
      ([k, label]) =>
        `<optgroup label="${label}">${Object.keys(embedded.waves[k])
          .map(
            (id) =>
              `<option value="${id}" ${state.waveKey === id ? "selected" : ""}>${esc(demoWaves[id].title)}</option>`,
          )
          .join("")}</optgroup>`,
    )
    .join("");
}
function gotoWave(key) {
  if (state.imported || !has(demoWaves, key)) return;
  Object.assign(state, { tab: "waves", waveData: null, waveKey: key, reference: true });
  const c = wave();
  state.cursor = c.focus_ps ?? c.hypotheses?.[0]?.at_ps ?? c.first.time_ps;
  draw();
}
function relevantWave(routeKey) {
  if (state.imported || !embedded.waves || state.waveData) return "";
  const k = {
    c27: "drc-overlap",
    drc: "drc-overlap",
    xtrace: "x-single",
    pattern: "unknown",
    occ: "clock",
    timing: "timing",
    simulation: "recheck",
    scan: "enable",
  }[routeKey];
  if (!k) return "";
  return `<button class="link relatedDemo" data-wave-demo="${k}">${icon("trace")} 独立合成实验 · ${esc(demoWaves[k].title)} ${icon("arrow", 14)}</button>`;
}
function otherInspection(c) {
  const drc = c.kind === "drc",
    lbl = drc ? controlLabels : xLabels;
  const pulse = (role, title) => {
    const p = c.events[role][0];
    return `<div class="hypothesis"><h4>${title} · ${c.active[role] === "0" ? "低" : "高"}有效</h4>${p ? `<p>${timeLink(p[0])} 至 ${timeLink(p[1])}　持续 ${p[1] - p[0]} ps</p>` : `<p>${c.observation === "INCONCLUSIVE" ? "无法判定" : "窗口内无完整有效脉冲"}</p>`}</div>`;
  };
  const detail = drc
    ? `${pulse("source", "源端")}${pulse("control", "控制引脚")}
 <h3>Q 跳变　${timeLink(c.q)}</h3><p>在源端和控制脚之间核对逻辑反相与传输延时。并排查看完整窗口和时钟沿，检查相邻采样之间有无窄脉冲。</p>
 <div class="noticeSmall">${icon("alert", 16)}<span>未观察到脉冲只适用于该时窗和激励。单个负载不能代表全部路径，也不能自动豁免 DRC。</span></div>`
    : `<h3>首次观察到 X　${timeLink(c.firstX)}</h3>
 <p class="muted">${c.firstX === null ? "当前窗口没有可回溯的 X。" : c.onset === null ? "窗口开始时已未知，向前扩窗查起点。" : "该段 X 结束　" + timeLink(c.end)}</p>
 <h3>候选来源 · ${c.candidates.length}</h3>
 ${c.candidates
   .map(
     (
       v,
     ) => `<div class="hypothesis xCandidate"><h4>${esc(v.evidence_id)}　${esc(v.path)} ${timeLink(v.onset_ps)}</h4>
 <p>${esc(v.kind)} · ${esc(v.level.toUpperCase())}</p></div>`,
   )
   .join("")}
 <h3>已观察到的屏蔽 · ${c.masked}</h3>
 <p>${
   c.opened.length
     ? "放行时刻　" +
       c.opened
         .slice(0, 12)
         .map((t) => timeLink(t))
         .join(" ")
     : "无已记录的放行事件。"
 }</p>
 <div class="noticeSmall">${icon("alert", 16)}<span>上游 X 出现、路径放行与目标变为 X 可能在不同时刻。核对敏感输入、控制值和门延时，再用独立观测排除候选。</span></div>`;
  return `<aside class="panel inspector waveInfo"><div class="eyebrow">${icon("trace")} ${drc ? "异步控制" : "X 传播"} <span>${esc(c.key)}</span></div>
 <h2>${esc(lbl[c.observation])}</h2><div class="actionBody">${detail}</div></aside>`;
}
