const byId = (id) => document.getElementById(id);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const embedded = JSON.parse(byId("dataset").textContent);
const catalog = embedded.catalog;
const entries = Object.values(catalog);
const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const plain = (v, max = 200) => typeof v === "string" && v.length > 0 && v.length <= max;
const clip = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const iconPaths = {
  layers: '<path d="m3 7 9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5"/>',
  search: '<circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6"/>',
  import: '<path d="M4 15v5h16v-5M12 16V3m-5 5 5-5 5 5"/>',
  save: '<path d="M4 15v5h16v-5M12 3v13m-5-5 5 5 5-5"/>',
  trace: '<path d="M3 13h5V6h7v10h6M3 18h5M3 7h1M20 7h1"/>',
  chip: '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M3 9h2m-2 6h2m14-6h2m-2 6h2M9 3v2m6-2v2M9 19v2m6-2v2"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  arrow: '<path d="M4 12h15m-5-5 5 5-5 5"/>',
  plus: '<path d="M4 12h16M12 4v16"/>',
  minus: '<path d="M4 12h16"/>',
  focus: '<path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6"/><circle cx="12" cy="12" r="3"/>',
  list: '<path d="M9 5h12M9 12h12M9 19h12M3 5h1m-1 7h1m-1 7h1"/>',
  copy: '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M5 16H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
  next: '<path d="m9 5 7 7-7 7"/>',
  guide: '<circle cx="12" cy="12" r="9"/><path d="m16 8-2 6-6 2 2-6Z"/>',
  terminal: '<path d="m4 6 6 6-6 6M13 18h7"/>',
  alert: '<path d="M12 3 2 21h20Z M12 9v5m0 3v.1"/>',
  download: '<path d="M5 18v3h14v-3M12 3v12m-5-5 5 5 5-5"/>',
  docs: '<path d="M5 3h10l4 4v14H5Zm9 0v5h5M8 12h8m-8 4h6"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
};
const icon = (name, size = 17) =>
  `<svg class="icon" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${iconPaths[name] || ""}</svg>`;
const states = {
  PASS: "阶段通过",
  FAIL: "失败",
  INCOMPLETE: "证据不足",
  BLOCKED: "阻断",
  PLANNED: "仅规划",
  UNVERIFIED: "未验证",
};
const originLabels = {
  archive: "归档复核",
  native: "原生记录",
  synthetic: "合成示例",
  profile: "项目规划",
  guidance: "离线建议",
  field: "现场资料",
  exercise: "演练数据",
  "unbound-log": "独立日志",
};
const badgeNames = { observation: "记录", blocker: "阻断", warning: "待核", unknown: "缺件" };
const tabs = { board: "工程工作台", catalog: "功能选型", waves: "波形调试", agent: "Agent 架构" };
const state = {
  tab: "board",
  i: 0,
  route: "survey",
  view: "map",
  stage: null,
  node: null,
  fact: null,
  area: "全部",
  compare: null,
  zoom: 1,
  query: "",
  unknown: false,
  scopeIssue: null,
  layer: "host",
  waveKey: "clock",
  cursor: 200,
  reference: true,
  imported: false,
  waveData: null,
  projectIndex: embedded.projects,
  filter: "",
  detail: false,
};
const current = () => state.projectIndex[state.i];
const route = () => catalog[state.route];
function textScore(text, terms) {
  let score = 0;
  for (const term of terms) {
    let at = text.indexOf(term);
    while (at >= 0) {
      const end = at + term.length;
      if (
        !(/[a-z0-9]/.test(term[0]) && /[a-z0-9]/.test(text[at - 1] || "")) &&
        !(/[a-z0-9]/.test(term.at(-1)) && /[a-z0-9]/.test(text[end] || ""))
      ) {
        score = Math.max(score, 8 + Math.min(term.length, 12));
        break;
      }
      at = text.indexOf(term, at + 1);
    }
  }
  return score;
}
function findTarget(scene, query) {
  if (!query) return {};
  const rules = embedded.scopeSyntax;
  const scan = (key) => [...query.matchAll(new RegExp(rules[key], "g"))];
  const missing = { issue: "not_found" };
  const stages = new Set(),
    nodes = new Set();
  const numbers = scan("ordinal").map((m) => m[1] || m[2]);
  const digits = (id) => /^[0-9]+$/.test(id);
  if (digits(query) && scene.stages.some((s) => digits(s.id))) numbers.push(query);
  for (const number of numbers) {
    let matches = scene.stages.filter((s) => s.id === number);
    if (!matches.length)
      matches = scene.stages.filter(
        (s) => digits(s.id) && s.id.replace(/^0+/, "") === number.replace(/^0+/, ""),
      );
    if (!matches.length) return missing;
    matches.forEach((s) => stages.add(s));
  }
  const explicitNodes = new Set(scan("instance").map((m) => m[1]));
  const explicitStages = new Set(scan("stage").map((m) => m[1]));
  const prefixes = new Set(
    scene.stages.filter((s) => s.id.includes(".")).map((s) => s.id.toLowerCase().split(".")[0]),
  );
  const roots = new Set(scene.nodes.map((n) => n.id.toLowerCase().split("/")[0]));
  const exact = [...scene.stages, ...scene.nodes].some((r) => r.id.toLowerCase() === query);
  const tokens = new Set(exact ? [query] : scan("identifier").map((m) => m[0]));
  const numbered = new RegExp(rules.numbered);
  for (const token of tokens) {
    const explicit = explicitNodes.has(token) || explicitStages.has(token);
    if (token !== query && token.length < 3 && !explicit) continue;
    const found = scene.stages.filter(
      (r) =>
        r.id.toLowerCase() === token && (token === query || explicitStages.has(token) || /[._]/.test(token)),
    );
    if (found.length && !explicitNodes.has(token)) {
      found.forEach((r) => stages.add(r));
      continue;
    }
    const names = scene.nodes.filter((n) => [n.id.toLowerCase(), n.label.toLowerCase()].includes(token));
    if (names.length && !explicitStages.has(token)) names.forEach((n) => nodes.add(n));
    else if (
      explicit ||
      (token.includes(".") && prefixes.has(token.split(".")[0])) ||
      (token.includes("/") && roots.has(token.split("/")[0])) ||
      numbered.test(token)
    )
      return missing;
  }
  if (stages.size + nodes.size > 1) return { issue: "ambiguous" };
  return { stage: [...stages][0], node: [...nodes][0] };
}
function choose(scene, question = "") {
  const scores = Object.fromEntries(entries.map((c) => [c.id, scene.focus.includes(c.id) ? 5 : 0]));
  scene.facts.forEach((f) => f.routes.forEach((k, i) => (scores[k] = Math.max(scores[k], f.priority - i))));
  if (!Object.values(scores).some(Boolean)) scores.survey = 1;
  const query = question.toLowerCase().replace(/\s+/g, " ").trim();
  const target = findTarget(scene, query);
  const subject = target.stage || target.node;
  const symptom = subject
    ? query.replace(new RegExp(embedded.scopeSyntax.identifier, "g"), (token) =>
        [subject.id.toLowerCase(), (subject.label || "").toLowerCase()].includes(token) ? " " : token
      ).trim()
    : query;
  let picked = "survey",
    max = -1,
    context = -1;
  for (const c of entries) {
    const phrase = (c.neutral || []).reduce((q, v) => q.replaceAll(v, " "), symptom);
    const hit = symptom === c.id ? 30 : textScore(phrase, [...c.terms, c.name.toLowerCase()]);
    const s = hit ? hit + c.priority : Number(!!textScore(phrase, c.fallback || []));
    if (s > max || (s === max && scores[c.id] > context)) {
      picked = c.id;
      max = s;
      context = scores[c.id];
    }
  }
  if (target.stage && (!max || target.stage.id.toLowerCase() === query))
    return { ...target, key: target.stage.recommended };
  if (target.node && !max) return { ...target, key: target.node.recommended };
  return { ...target, key: query && max === 0 ? "survey" : picked, unknown: !!query && !max };
}
function selectProject(i) {
  Object.assign(state, {
    i,
    node: null,
    stage: null,
    view: "map",
    fact: null,
    zoom: 1,
    query: "",
    unknown: false,
    scopeIssue: null,
    compare: null,
    waveData: null,
    waveKey: "clock",
    cursor: 200,
    reference: true,
    filter: "",
    area: "全部",
    detail: false,
  });
  state.route = choose(current()).key;
  byId("query").value = "";
  byId("project").innerHTML = state.projectIndex
    .map((p, n) => `<option value="${n}">${esc(p.title)}</option>`)
    .join("");
  byId("project").value = String(i);
  state.tab = "board";
  draw();
}
function setRoute(key, reset = true) {
  if (!has(catalog, key)) return;
  state.route = key;
  state.compare = null;
  state.unknown = false;
  state.scopeIssue = null;
  state.fact = null;
  state.detail = false;
  if (reset) {
    state.query = "";
    byId("query").value = "";
  }
}
function search() {
  const q = byId("query").value.trim();
  const found = choose(current(), q);
  setRoute(found.key, false);
  Object.assign(state, {
    unknown: found.unknown && !found.issue,
    scopeIssue: found.issue || null,
    tab: "board",
    node: found.node?.id || null,
    stage: found.stage?.id || null,
    query: q,
    view: found.stage ? "steps" : "map",
    zoom: 1,
  });
  draw();
  focusResult();
}
function localFacts() {
  if (state.scopeIssue) return [];
  return current().facts.filter(
    (f) => (!state.stage || f.stage === state.stage) && (!state.node || f.instances?.includes(state.node)),
  );
}
function factsFor(k) {
  const matching = localFacts()
    .filter((f) => f.routes.includes(k))
    .sort((a, b) => b.priority - a.priority);
  if (state.fact) return matching.filter((f) => f.id === state.fact);
  return matching;
}
function nextCheck(k) {
  if (state.scopeIssue) return embedded.scopeSyntax.messages[state.scopeIssue];
  const specific =
    factsFor(k).find((f) => f.hint && (f.routes[0] === k || (k === "retarget" && f.routes[0] === "access")))
      ?.hint || "";
  return specific + catalog[k].first;
}
function command(k) {
  const recipe = catalog[k].recipe;
  const key = current().kind;
  let line = embedded.commands[recipe];
  if (embedded.source === "examples" && !state.imported && ["plan", "review"].includes(recipe)) {
    const builtIn = {
      flat: "examples/flat.json",
      tam: "examples/tam.json",
      chiplet: "examples/chiplet.json",
      hybrid: "examples/hybrid.json",
    };
    if (has(builtIn, key)) line = line.replace('"$PROFILE" --root "$ROOT_DIR"', builtIn[key]);
    else if (key === "ssn" || key === "stack") line = line.replace('"$PROFILE"', key);
  }
  return line;
}
function stepCommand(k) {
  const cmd = command(k);
  const inputs = {
    ROOT_DIR: "工程根目录",
    PROFILE: "项目配置或 ssn、stack",
    LOG: "原始日志",
    NETLIST: "对应网表",
    WAVE: "故障波形",
    CASE: "已绑定的调查清单",
    RUN_DIR: "同次运行目录",
    BUNDLE: "核级材料清单",
    BEFORE: "旧清单",
    AFTER: "新清单",
    BUDGET: "预算表",
  };
  const help = Object.entries(inputs)
    .filter(([a]) => cmd.includes("$" + a))
    .map(([a, b]) => a + " 为" + b)
    .join("，");
  return `<div class="terminal"><div class="terminalTitle">${icon("terminal", 16)}${help ? "命令模板" : "离线命令"}
 <button data-copy="${k}" title="复制命令" aria-label="复制命令">${icon("copy", 15)}复制</button></div>
 <code>${esc(cmd)}</code></div>${help ? `<p class="micro">执行前设置变量，${esc(help)}。</p>` : ""}`;
}
function routeLink(k) {
  return `<button class="link" data-route-link="${k}">${esc(catalog[k].name)} ${icon("arrow", 14)}</button>`;
}
function scopeHeader() {
  const s = current(),
    counts = s.counts;
  const origin = originLabels[s.origin] || "本地文件";
  const archive = [
    ["脚本", s.archive?.script_mismatches],
    ["输入", s.archive?.input_mismatches],
  ]
    .map(([label, changes]) =>
      changes?.length
        ? `<span class="badge amber" title="历史记录通过 ${s.archive.passed} 步，变更阶段及下游需复核">${label}待核对 · ${esc(changes.slice(0, 3).join("、"))}${changes.length > 3 ? " 等 " + changes.length + " 步" : ""}</span>`
        : "",
    )
    .join("");
  const target = s.requested_target ? `本次目标 ${esc(s.requested_target)} · ` : "";
  return `<div class="scopeHead"><div><span class="badge ${s.origin === "archive" ? "blue" : ""}">${esc(origin)}</span>
 <span class="mono projectid">${esc(s.project_id)}</span>${archive}${state.imported ? '<span class="badge amber">外部快照 · 待复核</span>' : ""}</div>
 <div class="micro">${target}${s.revision && s.revision !== "unknown" ? `版本 ${esc(s.revision)} · ` : ""}${counts.total ? `项目 ${counts.total} 步` : "局部分析"}${counts.full_flow === null ? " · 未纳入实跑" : counts.full_flow ? " · 记录完整" : " · 全流程未完成"}</div></div>`;
}
function switcher() {
  return `<div class="segment" aria-label="图纸选择"><button data-show="map" aria-pressed="${state.view === "map"}">测试架构</button><button data-show="steps" aria-pressed="${state.view === "steps"}">阶段依赖</button></div>`;
}
function stageStrip() {
  const s = current(),
    c = s.counts;
  if (!s.stages.length) return "";
  const strip = s.stages
    .map(
      (st, i) =>
        `<button data-stage="${esc(st.id)}" class="unit ${st.state} ${st.id === state.stage ? "chosen" : ""}" title="${esc(st.id)} · ${states[st.state]}" aria-label="${esc(st.id)} · ${states[st.state]}"></button>`,
    )
    .join("");
  return `<div class="stageStatus"><div class="scopeNumbers"><span>${c.recorded ? "阶段通过" : "计划范围"}</span>
 <strong>${c.recorded ? c.passed : s.stages.length}<small> / ${c.total}</small></strong>
 <div class="strip">${strip}</div></div>
 <div class="legend">${Object.keys(states)
   .filter((k) => s.stages.some((r) => r.state === k))
   .map(
     (k) =>
       `<span><i class="dot ${k}"></i>${states[k]} ${s.stages.filter((r) => r.state === k).length}</span>`,
   )
   .join("")}
 <button class="link toStages" data-show="steps">逐步查看 ${icon("next", 14)}</button></div></div>`;
}
function selection() {
  const s = current(),
    st = s.stages.find((x) => x.id === state.stage),
    n = s.nodes.find((x) => x.id === state.node);
  let label = "当前视图",
    desc = "点选对象或阶段，查看适用功能和复验条件。";
  if (n) {
    label = n.id;
    desc = [
      n.definition,
      ...n.controls.map((c) =>
        [c.id, c.mode, c.clock, c.selection != null ? "选择 " + c.selection : ""].filter(Boolean).join(" · "),
      ),
    ].join("　");
  }
  if (st) {
    label = st.id;
    desc =
      states[st.state] +
      " · " +
      st.object +
      (st.needs.length ? " · 依赖 " + st.needs.join("、") : " · 无前置阶段");
  }
  if (state.scopeIssue) {
    label = "待确认范围";
    desc = embedded.scopeSyntax.messages[state.scopeIssue];
  } else if (!st && !n && s.kind === "ssn" && s.switches.length) {
    label = s.switches[0].mux;
    desc = "静态选择关系。各实例需分别验证访问和重定向。";
  }
  const links = n ? n.routes.slice(0, 4).map(routeLink).join("") : "";
  return `<div id="selection" class="selected"><div>${icon("focus", 16)} <strong class="mono">${esc(label)}</strong><span>${esc(desc)}</span></div>${links ? `<div class="flowLinks">${links}</div>` : ""}</div>`;
}
function reviewPanel() {
  const s = current(),
    r = route(),
    facts = factsFor(r.id);
  const evidence = facts[0];
  const urgent = s.facts.find((f) => f.severity === "blocker" && !facts.includes(f));
  const support = state.query
    ? "按问题选型"
    : state.node || state.stage || state.fact
      ? "关联功能"
      : evidence && evidence.priority > 20
        ? "根据当前证据"
        : "按项目目标";
  return `<aside class="panel inspector" id="advice" tabindex="-1"><div class="eyebrow">${icon("guide", 18)} 下一步建议 <span>${support}</span></div>
 <h2>${esc(r.name)}</h2><p class="lede">${esc(r.target)}</p>
 ${state.unknown ? '<p class="warning">问题还不够明确。可用规则号、目标信号、设计阶段或具体错误重新检索。</p>' : ""}
 ${urgent ? `<button class="warning danger" data-fact="${esc(urgent.id)}">项目另有阻断 · ${esc(urgent.id)}　${esc(urgent.title)} · ${esc(clip(urgent.detail, 88))}</button>` : ""}
 ${evidence ? `<button class="finding" data-fact="${esc(evidence.id)}"><span><b>${esc(evidence.id)}</b> ${esc(evidence.title)} ${icon("next", 15)}</span>${esc(clip(evidence.detail, 130))}</button>` : state.scopeIssue ? '<p class="warning">范围待确认，暂不引用其他对象的证据。</p>' : '<p class="noProof">当前范围暂无该项实测证据，以下为检查方法。</p>'}
 <div class="actionBody"><h3>先做什么</h3><p>${esc(nextCheck(r.id))}</p>
 <div class="branches"><div><b>符合预期</b><span>${esc(r.expected)}</span></div><div><b>不符或缺件</b><span>${esc(r.otherwise)}</span></div></div>
 <div class="noticeSmall">${icon("alert", 16)}<span>${esc(r.caution)}</span></div></div>
 <details ${state.detail ? "open" : ""} id="methods"><summary>所需输入与命令 ${icon("next", 16)}</summary>
 <ul>${r.inputs.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>${stepCommand(r.id)}</details>
 ${relevantWave(r.id)} <button class="wideBtn" data-view-picker="${r.id}">比较相邻功能 ${icon("arrow")}</button></aside>`;
}
function measurements() {
  const ids = new Set(
    localFacts()
      .filter((f) => !state.fact || f.id === state.fact)
      .map((f) => f.stage),
  );
  const m = current().measurements,
    coverage = Object.entries(m.coverage).filter(([k]) => ids.has(k));
  const compares = m.compares.filter((item) => ids.has(item.stage));
  if (state.route === "coverage" && coverage.length) {
    const rows = coverage
      .map(
        ([k, x]) =>
          `<tr><th>${esc(k)}</th>${[x.total, x.relevant, x.effectiveness].map((v) => `<td>${v == null ? "未知" : esc(v) + "%"}</td>`).join("")}</tr>`,
      )
      .join("");
    return `<div class="matrix"><table><thead><tr><th>ATPG 阶段</th><th>总体测试覆盖率</th><th>相关故障</th><th>ATPG 有效性</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }
  if (state.route === "simulation" && compares.length) {
    return `<div class="matrix"><table><thead><tr><th>模式</th><th>加载</th><th>图样数</th><th>错配记录</th></tr></thead><tbody>${compares.map((r) => `<tr><th>${esc(r.mode)}</th><td>${esc(r.style)}</td><td>${esc(r.patterns ?? "未知")}</td><td>${esc(r.miscompares.length ? r.miscompares.join(" / ") : "未知")}</td></tr>`).join("")}</tbody></table></div>`;
  }
  return "";
}
function evidenceList() {
  const s = current(),
    facts = localFacts().sort((a, b) => b.priority - a.priority);
  const m = measurements();
  return `<section class="panel evidence"><div class="panelTitle"><h2>${icon("docs", 18)} 工程证据 <small>${facts.length}</small></h2>
 <button class="link" id="allEvidence">全项目证据 ${icon("arrow", 15)}</button></div>
 ${m}
 ${
   facts.length
     ? facts
         .slice(0, m ? 3 : 5)
         .map(
           (
             f,
           ) => `<button data-fact="${esc(f.id)}" class="evidenceRow"><span class="eid">${esc(f.id)}</span><span class="badge ${f.severity}">${badgeNames[f.severity]}</span>
 <span class="eTitle">${esc(f.title)}</span><span class="eDetail">${esc(f.detail)}</span>${icon("next", 14)}</button>`,
         )
         .join("")
     : '<p class="padded">当前没有可引用的工程证据。</p>'
 }</section>`;
}
function board() {
  const content = state.view === "steps" ? stepsView() : mapView();
  return `<div class="boardLayout"><div class="left"><section class="panel drawing">
 <div class="panelTitle"><h2>${icon("chip", 19)} 项目视图</h2>${switcher()}</div>
 ${content}${selection()}${stageStrip()}</section>${evidenceList()}</div>${reviewPanel()}</div>`;
}

function featureCard(r, a) {
  return `<section class="featureFacts"><div class="cardKicker">${a}<span>${esc(r.support)}</span></div><h2>${esc(r.name)}</h2>
 <p class="lede">${esc(r.target)}</p><h3>所需输入</h3>
 <ul>${r.inputs.map((n) => `<li>${esc(n)}</li>`).join("")}</ul><h3>第一项验证</h3><p>${esc(nextCheck(r.id))}</p>
 <h3>判断边界</h3><p>${esc(r.caution)}</p>
 <button class="wideBtn" data-use="${r.id}">在项目中查看 ${icon("arrow")}</button></section>`;
}
function comparePanel() {
  const r = route();
  const options = Array.from(new Set([...r.other, ...entries.map((x) => x.id)])).filter((k) => k !== r.id);
  const alt = catalog[state.compare || options[0]];
  return `<section class="panel compare" id="comparePanel">
 <div class="panelTitle"><h2>功能对比</h2><label class="selectLine">与<select id="compare" aria-label="比较功能">${options.map((k) => `<option value="${k}" ${k === alt.id ? "selected" : ""}>${esc(catalog[k].name)}</option>`).join("")}</select>比较</label></div>
 <div class="pair">${featureCard(r, "当前选择")}${featureCard(alt, "对照功能")}</div>
 <div class="related"><b>相邻功能</b>${r.other.map(routeLink).join("")}</div>
 <div class="compareCommand">${stepCommand(r.id)}</div>
 </section>`;
}
function catalogView() {
  const areas = [...new Set(entries.map((r) => r.area))];
  return `<div class="sectionIntro"><div><h1>功能选型</h1><p>按工程目标查找，比较使用条件和所需材料。</p></div>
 <span class="mono">${entries.length} 项功能 / ${areas.length} 类任务</span></div>
 <div class="catalogGrid"><section class="panel functions"><label class="finder">${icon("search")}<input id="filter" type="search" aria-label="筛选功能" placeholder="名称、缩写或现象" value="${esc(state.filter)}"></label>
 <div class="fnList">${areas
   .map(
     (area) =>
       `<div class="fnGroup"><h3>${area}</h3>${entries
         .filter((c) => c.area === area)
         .map(
           (c) =>
             `<button data-pick="${c.id}" aria-pressed="${c.id === state.route}"><span>${esc(c.name)}</span>${icon("next", 14)}</button>`,
         )
         .join("")}</div>`,
   )
   .join("")}
 <p id="emptyList" hidden>没有找到匹配项，试试缩写或清空筛选。</p></div></section>${comparePanel()}</div>`;
}
function filterFunctions() {
  const p = state.filter.toLowerCase().trim();
  for (const el of $$("[data-pick]")) {
    const c = catalog[el.dataset.pick];
    el.hidden = !!p && ![c.name, c.area, c.target, ...c.terms].some((x) => x.toLowerCase().includes(p));
  }
  for (const group of $$(".fnGroup")) group.hidden = !group.querySelector("button:not([hidden])");
  byId("emptyList").hidden = !!document.querySelector("[data-pick]:not([hidden])");
}
function draw() {
  const focus = document.activeElement;
  const list = document.querySelector(".fnList");
  const previous = list?.scrollTop;
  byId("app").dataset.route = state.route;
  $$("[data-tab]").forEach((btn) =>
    btn.setAttribute("aria-current", state.tab === btn.dataset.tab ? "page" : "false"),
  );
  const main = byId("main");
  main.innerHTML =
    (["board", "catalog"].includes(state.tab) ? scopeHeader() : "") +
    { board, catalog: catalogView, agent: agentView, waves: waveView }[state.tab]();
  if (state.tab === "catalog") {
    filterFunctions();
    const fresh = document.querySelector(".fnList");
    const selected = fresh.querySelector('button[aria-pressed="true"]');
    if (list) fresh.scrollTop = previous;
    if (
      selected &&
      !selected.hidden &&
      (selected.offsetTop < fresh.scrollTop ||
        selected.offsetTop + selected.offsetHeight > fresh.scrollTop + fresh.clientHeight)
    )
      fresh.scrollTop = Math.max(0, selected.offsetTop - fresh.clientHeight / 2);
  }
  if (byId("mapSvg")) byId("mapSvg").style.setProperty("--zoom", state.zoom);
  if (state.tab === "board" && state.stage && state.view === "steps") {
    const a = main.querySelector(".stepRow.selectedStep");
    if (a) {
      const s = a.parentElement;
      s.scrollTop = Math.max(0, a.offsetTop - s.clientHeight / 2 + 25);
    }
  }
  if (state.tab === "waves") bindWave();
  byId("export").disabled = state.tab === "waves" || state.tab === "agent";
  if (focus && !focus.isConnected) {
    const key = ["node", "layer", "pick", "stage", "show"].find((k) => focus.hasAttribute("data-" + k));
    const next = key
      ? $$("[data-" + key + "]").find((el) => el.dataset[key] === focus.dataset[key])
      : byId(focus.id);
    next?.focus({ preventScroll: true });
  }
}
function focusResult() {
  if (innerWidth < 970 && state.tab === "board") byId("advice").focus();
}
let toast;
function notice(message) {
  const n = byId("notice");
  n.textContent = message;
  n.classList.add("visible");
  clearTimeout(toast);
  toast = setTimeout(() => n.classList.remove("visible"), 4300);
}
function dialog(title, body) {
  byId("modalBody").innerHTML = `<h2 id="dialogTitle">${esc(title)}</h2>${body}`;
  if (!byId("modal").open) byId("modal").showModal();
}
function showEvidence(id) {
  const facts = current().facts.filter((f) => !id || f.id === id);
  dialog(
    id ? "证据详情" : "全项目证据",
    facts
      .map(
        (f) => `<section class="eBox"><h3><span class="eid">${esc(f.id)}</span> ${esc(f.title)}
 <span class="badge ${f.severity}">${esc(originLabels[f.origin] || "本地")}</span></h3>
 <p>${esc(f.detail)}</p><code>${esc(f.ref)}</code><div class="flowLinks">${f.routes.map((k) => `<button class="link" data-from-evidence="${k}" data-ref="${esc(f.id)}">${esc(catalog[k].name)} ${icon("arrow", 14)}</button>`).join("")}</div></section>`,
      )
      .join("") || "<p>尚无可复核的结果。</p>",
  );
}
function help() {
  dialog(
    "用自己的项目工作",
    `<h3>1　从现有工程生成快照</h3><p>在部署目录设置 PROFILE 和 ROOT_DIR，分别指向配置文件和工程根目录。内置项目名可用 ssn 或 stack。</p>
 <pre>python3.9 -IB dft.pyz workbench -p "$PROFILE" --root "$ROOT_DIR" --format json --out project.json</pre>
 <p>可增加 <code>--run-dir</code>、<code>--log</code> 或 <code>--bundle</code>。需要单独的网页时省略格式参数，改用新的 .html 输出文件。</p>
 <h3>2　导入并选择目标</h3><p>点击“导入快照”，选择刚生成的 JSON。点击图上实例、阶段或搜索问题，核对证据编号和反证。使用“功能选型”比较相邻功能。</p>
 <h3>3　在可信终端执行检查</h3><p>展开“所需输入与命令”。所示命令只做本地检查，需先提供相应输入文件。需要 Qwen 或其他批准模型时，参阅 Agent 架构和部署说明。</p>
 <p class="warning">页面不会上传项目，也不会更新后台状态。刷新恢复打开时的内容。快照和导出复核单可能含设计标识与测量值，仅限获准环境使用。</p>`,
  );
}
function download(obj, filename) {
  const blob = new Blob([JSON.stringify(obj, null, 2) + "\n"], { type: "application/json" });
  const url = URL.createObjectURL(blob),
    a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function exportReview() {
  const s = current(),
    r = route();
  const record = ({ id, title, detail, ref, origin, severity }) => ({
    id,
    title,
    detail,
    ref,
    origin,
    severity,
  });
  download(
    {
      schema: "dft.review.v1",
      project: s.project_id,
      revision: s.revision,
      origin: s.origin,
      from_import: state.imported,
      object: state.node,
      scope_issue: state.scopeIssue,
      stage: state.stage,
      project_scope_sha256: s.project_scope_sha256,
      check: r.name,
      evidence: factsFor(r.id).map(record),
      blockers: s.facts.filter((f) => f.severity === "blocker").map(record),
      inputs: r.inputs,
      action: nextCheck(r.id),
      expected: r.expected,
      otherwise: r.otherwise,
      boundary: r.caution,
      actual_observation: "",
      remaining_risk: "",
      execution_authorized: false,
      signoff_granted: false,
    },
    "dft-review.json",
  );
}
async function copyCommand(k) {
  const line = command(k);
  try {
    await navigator.clipboard.writeText(line);
    notice("命令已复制。请先核对输入和环境变量。");
  } catch {
    dialog("选择并复制命令", `<textarea readonly rows="5" id="manualCopy">${esc(line)}</textarea>`);
    byId("manualCopy").select();
  }
}
function validateProject(s) {
  const short = (x) => plain(x, 512);
  const array = (x, n) => Array.isArray(x) && x.length <= n;
  const key = (x) => typeof x === "string" && has(catalog, x);
  const list = (x) => array(x, 40) && x.every(key);
  const num = (x) => Number.isSafeInteger(x) && x >= 0 && x <= 10000000;
  const obj = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
  if (
    !obj(s) ||
    s.schema !== embedded.schema ||
    !short(s.project_id) ||
    !short(s.title) ||
    !short(s.kind) ||
    !(s.revision === null || short(s.revision)) ||
    !(
      s.project_scope_sha256 === null ||
      (typeof s.project_scope_sha256 === "string" && /^[0-9a-f]{64}$/.test(s.project_scope_sha256))
    ) ||
    !short(s.origin) ||
    !has(originLabels, s.origin) ||
    !list(s.focus) ||
    !array(s.capabilities, 512) ||
    !s.capabilities.every(short) ||
    !array(s.requested_stages, 4096) ||
    !s.requested_stages.every(short) ||
    !array(s.sources, 4) ||
    !s.sources.every((x) => ["project", "run", "log", "bundle"].includes(x)) ||
    new Set(s.sources).size !== s.sources.length ||
    !obj(s.counts) ||
    ![s.counts.recorded, s.counts.total, s.counts.passed].every(num) ||
    s.counts.passed > s.counts.recorded ||
    s.counts.recorded > s.counts.total ||
    ![true, false, null].includes(s.counts.request) ||
    ![true, false, null].includes(s.counts.full_flow) ||
    !array(s.nodes, 4096) ||
    !array(s.stages, 4096) ||
    !array(s.edges, 8192) ||
    !array(s.switches, 1024) ||
    !array(s.facts, 4096)
  )
    return false;
  if (
    !s.nodes.every(
      (n) =>
        obj(n) &&
        short(n.id) &&
        short(n.label) &&
        short(n.definition) &&
        key(n.recommended) &&
        list(n.routes) &&
        array(n.controls, 512) &&
        n.controls.every(
          (c) => obj(c) && Object.entries(c).every(([k, v]) => short(v) || (k === "selection" && num(v))),
        ),
    ) ||
    !s.edges.every(
      (e) => short(e.source) && short(e.target) && short(e.kind) && (short(e.label) || e.label === ""),
    ) ||
    !s.stages.every(
      (r) =>
        short(r.id) &&
        short(r.object) &&
        short(r.state) &&
        has(states, r.state) &&
        key(r.route) &&
        key(r.recommended) &&
        array(r.needs, 4096) &&
        r.needs.every(short),
    ) ||
    !s.switches.every((r) => short(r.mux) && array(r.instances, 4096) && r.instances.every(short)) ||
    !s.facts.every(
      (f) =>
        short(f.id) &&
        (f.hint === undefined || plain(f.hint, 4096)) &&
        (f.stage === undefined || short(f.stage)) &&
        (f.instances === undefined || (array(f.instances, 4096) && f.instances.every(short))) &&
        short(f.title) &&
        plain(f.detail, 16384) &&
        list(f.routes) &&
        num(f.priority) &&
        short(f.ref) &&
        short(f.severity) &&
        has(badgeNames, f.severity) &&
        short(f.origin) &&
        has(originLabels, f.origin),
    )
  )
    return false;
  const nodeIds = new Set(s.nodes.map((n) => n.id));
  if (!s.edges.every((e) => nodeIds.has(e.source) && nodeIds.has(e.target) && e.source !== e.target))
    return false;
  for (const group of [s.nodes, s.stages, s.facts])
    if (new Set(group.map((n) => n.id)).size !== group.length) return false;
  const ids = new Set(s.stages.map((r) => r.id));
  if (!s.stages.every((r) => r.needs.every((ref) => ref !== r.id && ids.has(ref)))) return false;
  const { total, recorded, passed, request, full_flow } = s.counts;
  const run = s.sources.includes("run");
  const observed = s.stages.filter((r) => ["PASS", "FAIL", "INCOMPLETE"].includes(r.state)).length;
  if (
    s.stages.length > total ||
    recorded > s.stages.length ||
    observed > recorded ||
    s.stages.filter((r) => r.state === "PASS").length !== passed ||
    (full_flow === true && (!total || total !== passed || request !== true)) ||
    (run && (!["archive", "native"].includes(s.origin) || request === null || full_flow === null)) ||
    (!run && (["archive", "native"].includes(s.origin) || recorded || request !== null || full_flow !== null))
  )
    return false;
  if (
    !s.facts.every(
      (f) => (!f.stage || ids.has(f.stage)) && (!f.instances || f.instances.every((id) => nodeIds.has(id))),
    )
  )
    return false;
  if (!s.requested_stages.every((id) => ids.has(id))) return false;
  if (
    s.requested_target !== undefined &&
    (!short(s.requested_target) || !s.requested_stages.includes(s.requested_target))
  )
    return false;
  if (s.archive !== undefined) {
    const a = s.archive;
    if (
      !["archive", "native"].includes(s.origin) ||
      !obj(a) ||
      !num(a.passed) ||
      a.passed > recorded ||
      a.passed < passed ||
      !array(a.script_mismatches, 4096) ||
      !a.script_mismatches.every((id) => ids.has(id)) ||
      (a.input_mismatches !== undefined &&
        (!array(a.input_mismatches, 4096) || !a.input_mismatches.every((id) => ids.has(id)))) ||
      ((a.script_mismatches.length || a.input_mismatches?.length) &&
        (s.project_scope_sha256 !== null || full_flow))
    )
      return false;
  }
  const m = s.measurements;
  return (
    obj(m) &&
    obj(m.coverage) &&
    Object.keys(m.coverage).every((k) => run && ids.has(k)) &&
    Object.values(m.coverage).every(
      (x) =>
        obj(x) &&
        [x.total, x.relevant, x.effectiveness].every(
          (v) => v === null || (Number.isFinite(v) && v >= 0 && v <= 100),
        ),
    ) &&
    array(m.compares, 8192) &&
    m.compares.every(
      (x) =>
        obj(x) &&
        run &&
        ids.has(x.stage) &&
        short(x.mode) &&
        short(x.style) &&
        (x.patterns === null || num(x.patterns)) &&
        array(x.miscompares, 4096) &&
        x.miscompares.every(num),
    )
  );
}
async function importProject(file) {
  try {
    if (!file || file.size > 8388608) throw Error();
    const input = JSON.parse(await file.text());
    if (
      input.schema !== embedded.schema ||
      !Array.isArray(input.projects) ||
      input.projects.length !== 1 ||
      input.source !== "project" ||
      !validateProject(input.projects[0])
    )
      throw Error();
    state.imported = true;
    state.projectIndex = input.projects;
    selectProject(0);
    notice("已载入本地项目。请核对快照版本和原始报告。");
  } catch {
    notice("无法导入。请选择 workbench 生成的单项目 JSON 快照，最大 8 MiB。");
  } finally {
    byId("import").value = "";
  }
}
function handleClick(e) {
  const b = e.target.closest("button,[data-node],[data-layer]");
  if (!b) return;
  const d = b.dataset;
  if (d.tab) {
    state.tab = d.tab;
    draw();
    return;
  }
  if (d.show) {
    state.view = d.show;
    state.zoom = 1;
    draw();
    return;
  }
  if (d.zoom) {
    zoomMap(d.zoom);
    return;
  }
  if (d.node) {
    selectNode(d.node);
    return;
  }
  if (d.stage) {
    selectStage(d.stage);
    return;
  }
  if (d.fact) {
    showEvidence(d.fact);
    return;
  }
  if (d.fromEvidence) {
    byId("modal").close();
    setRoute(d.fromEvidence);
    state.fact = d.ref;
    state.node = null;
    state.stage = null;
    draw();
    focusResult();
    return;
  }
  if (d.pick || d.routeLink || d.use || d.viewPicker) {
    const key = d.pick || d.routeLink || d.use || d.viewPicker;
    setRoute(key);
    if (d.use || d.pick) {
      state.node = null;
      state.stage = null;
    }
    if (d.use) state.tab = "board";
    if (d.viewPicker) {
      state.tab = "catalog";
      state.filter = "";
    }
    draw();
    if (state.tab === "catalog" && innerWidth < 820) byId("comparePanel").scrollIntoView({ block: "start" });
    else focusResult();
    return;
  }
  if (d.copy) {
    copyCommand(d.copy);
    return;
  }
  if (d.layer) {
    selectLayer(d.layer);
    return;
  }
  if (d.waveDemo) {
    gotoWave(d.waveDemo);
    return;
  }
  if (d.time) {
    moveCursor(Number(d.time));
    return;
  }
  if (b.id === "help") help();
  if (b.id === "inBtn") byId("import").click();
  if (b.id === "allEvidence") showEvidence();
  if (b.id === "export") exportReview();
  if (b.id === "waveOpen") byId("waveFile").click();
  if (b.id === "waveClear") {
    state.waveData = null;
    state.waveKey = "clock";
    state.cursor = 200;
    draw();
  }
}
function start() {
  $$("[data-icon]").forEach((n) => (n.innerHTML = icon(n.dataset.icon, 18)));
  byId("search").addEventListener("submit", (e) => {
    e.preventDefault();
    search();
  });
  document.addEventListener("click", handleClick);
  document.addEventListener("keydown", (e) => {
    const b = e.target.closest("g[role=button]");
    if (b && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      handleClick(e);
    }
  });
  document.addEventListener("change", (e) => {
    const input = e.target;
    if (input.id === "project") selectProject(Number(input.value));
    if (input.id === "nodeChoice") selectNode(input.value);
    if (input.id === "layerChoice") selectLayer(input.value);
    if (input.id === "compare") {
      state.compare = input.value;
      draw();
    }
    if (input.id === "import" && input.files[0]) importProject(input.files[0]);
    if (input.id === "waveFile" && input.files[0]) importWave(input.files[0]);
    if (input.id === "wavecase") gotoWave(input.value);
    if (input.id === "reference") {
      state.reference = input.checked;
      draw();
    }
  });
  document.addEventListener("input", (e) => {
    const input = e.target;
    if (input.id === "filter") {
      state.filter = input.value;
      filterFunctions();
    }
    if (input.id === "cursor") moveCursor(Number(input.value));
  });
  document.addEventListener(
    "toggle",
    (e) => {
      if (e.target.id === "methods" && e.target.isConnected) state.detail = e.target.open;
    },
    true,
  );
  selectProject(0);
}
