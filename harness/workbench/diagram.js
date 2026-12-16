// Logical relationships only. No link or waveform is inferred from a PASS status.
function line(d, kind = "wire") {
  return `<path class="${kind}" d="${d}" fill="none"/>`;
}
function rect(x, y, w, h, cls, rx = 7) {
  return `<rect class="${cls}" x="${x}" y="${y}" width="${w}" height="${h}" rx="${rx}"/>`;
}
function label(x, y, t, cls = "dlabel", anchor = "middle") {
  return `<text class="${cls}" x="${x}" y="${y}" text-anchor="${anchor}">${esc(t)}</text>`;
}
function nodeGroup(n, body) {
  return `<g data-node="${esc(n.id)}" class="hardware ${state.node === n.id ? "active" : ""}" role="button" tabindex="0" aria-label="${esc(n.id)}"><title>${esc(n.id + " · " + n.definition)}</title>${body}</g>`;
}
function pins(x, y, w, h, step = 12) {
  let d = "";
  for (let i = 14; i < w - 10; i += step) d += `M${x + i} ${y - 4}v5M${x + i} ${y + h + 4}v-5`;
  for (let i = 13; i < h - 8; i += step) d += `M${x - 4} ${y + i}h5M${x + w + 4} ${y + i}h-5`;
  return line(d, "pins");
}
function chip(n, x, y, w = 200, h = 86, tone = "teal", subtitle = "") {
  const bottom = y + h,
    C = x + w / 2;
  let grids = "";
  const gridH = h > 100 ? 34 : 14;
  for (let j = 0; j < 3; j++) {
    for (let i = 0; i < 4; i++) {
      const hh = gridH / 3 - 1;
      grids += rect(x + w - 44 + i * 8, y + 10 + j * (hh + 1), 6, hh, "cell", 0.8);
    }
  }
  const enabled = state.node === n.id;
  const margin = w > 145 ? 15 : 11;
  const detail = subtitle || n.definition;
  return nodeGroup(
    n,
    `<g class="${tone}">${pins(x, y, w, h, 10)}
  ${rect(x, y + 3, w, h, "componentShadow", 9)}${rect(x, y, w, h, "component", 9)}
  <circle cx="${x + margin}" cy="${y + 14}" r="3.1" class="chipCorner"/>${grids}
  ${label(x + margin, y + (h > 100 ? 64 : 39), clip(n.label, Math.floor(w / 10)), "chipTitle", "start")}
  ${label(x + margin, y + (h > 100 ? 87 : 60), clip(detail, Math.floor(w / 7.6) - 3), "chipSub", "start")}
  ${h > 105 ? line(`M${x + margin} ${bottom - 20}h${w - 74}l9 -9h24`, "circuit") : ""}
  ${enabled ? rect(x - 7, y - 7, w + 14, h + 14, "highlight", 11) : ""}</g>`,
  );
}
function junction(x, y) {
  return `<circle cx="${x}" cy="${y}" r="4" class="junction"/>`;
}
function shell(name, aside) {
  return `${pins(46, 38, 768, 262, 16)}${rect(46, 38, 768, 262, "frame", 16)}
   ${label(66, 66, name, "frameTitle", "start")}${label(794, 66, aside, "frameNote", "end")}`;
}
function port(x, y, t, kind = "port") {
  return `${rect(x - 41, y - 17, 82, 34, kind, 7)}${label(x, y + 5, t, "portLabel")}`;
}
function ssnMap(s) {
  const mux = s.switches[0];
  const members = s.nodes.filter((n) => mux?.instances.includes(n.id));
  const rest = s.nodes.filter((n) => !mux?.instances.includes(n.id));
  if (
    s.switches.length !== 1 ||
    members.length !== 2 ||
    rest.length !== 1 ||
    members[0].definition !== members[1].definition ||
    rest[0].definition === members[0].definition
  )
    return genericMap(s);
  const n0 = members[0],
    n1 = members[1];
  return (
    shell("SSN   /   芯片级结构", "选择关系示意 · 连续性待验证") +
    rect(203, 81, 341, 198, "zone", 14) +
    line("M146 178H229M279 178H303V130H338 M303 178V226H338", "wire") +
    line("M151 178H177V287H688V257", "relation") +
    junction(177, 178) +
    junction(303, 178) +
    port(112, 178, "SSN") +
    `<g class="mux"><path d="M229 136L279 153V203L229 220Z"/><path d="M235 151V205" class="muxSlot"/>
   ${label(256, 183, "MUX", "muxText")}${label(252, 244, mux.mux, "monoLabel")}</g>` +
    label(101, 214, "网络入口", "dsub") +
    chip(n0, 338, 93, 187, 74) +
    chip(n1, 338, 189, 187, 74) +
    chip(rest[0], 587, 107, 201, 146, "blue") +
    label(395, 321, "同一核定义的两个实例", "dsub") +
    label(687, 321, "独立核定义", "dsub")
  );
}
function tamMap(s) {
  const n = s.nodes.filter((r) => r.controls.length);
  if (n.length !== 2 || s.nodes.length > 3 || n.some((r) => r.controls.length !== 1)) return genericMap(s);
  const top = s.nodes.find((r) => !r.controls.length);
  return (
    shell("TAM   /   实例选择", "声明路径与独立观察") +
    line("M157 179H260V122H345 M260 178V230H345", "wire") +
    n
      .map((r, i) =>
        s.stages.some((st) => st.state === "BLOCKED" && st.instance === r.id)
          ? line(i ? "M260 178V230H345" : "M260 178V122H345", "wireBlocked")
          : "",
      )
      .join("") +
    junction(260, 178) +
    (top ? chip(top, 73, 144, 145, 74, "blue", "TAM") : port(154, 178, "TAM")) +
    n
      .map((r, i) => {
        const y = 85 + i * 108,
          ctrl = r.controls[0];
        const bad = s.stages.some((st) => st.state === "BLOCKED" && st.instance === r.id);
        return (
          chip(r, 345, y, 213, 78, bad ? "amber" : "teal") +
          label(303, y + 25, clip(ctrl.id || "", 8), "monoLabel") +
          line(`M566 ${y + 38}h26`, "relation") +
          label(
            611,
            y + 32,
            ctrl.selection == null ? "选择值待查" : "期望选择 " + clip(String(ctrl.selection), 12),
            "dlabel",
            "start",
          ) +
          label(611, y + 55, bad ? "阶段受阻 · 核对路径" : "声明路径 · 待实测", bad ? "warnTxt" : "dsub", "start")
        );
      })
      .join("")
  );
}
function singleMap(s) {
  const n = s.nodes[0];
  if (!n || s.nodes.length !== 1 || !s.capabilities?.includes("scan")) return genericMap(s);
  const p = n.controls[0] || {};
  let cells = "";
  for (let i = 0; i < 5; i++)
    cells += rect(279 + i * 63, 171, 42, 34, "scanCell", 4) + label(300 + i * 63, 193, "Q", "monoLabel");
  return (
    shell("SINGLE DIE   /   扫描逻辑", "概念路径 · 单元数量为示意") +
    line("M177 188H691 M153 125H241V152H552M299 152V173M362 152V173M425 152V173M488 152V173M551 152V173", "wire") +
    port(136, 188, clip(p.entry || "SI", 10)) +
    port(716, 188, clip(p.return || "SO", 10)) +
    label(153, 114, clip(p.clock || "CLK", 20), "monoLabel") +
    nodeGroup(
      n,
      `<g class="teal">${pins(242, 89, 370, 166)}${rect(242, 89, 370, 166, "scanFrame", 10)}
  ${label(428, 124, clip(n.label, 28), "chipTitle")}${cells}${label(428, 235, clip(p.mode || n.definition, 33), "monoLabel")}</g>`,
    )
  );
}
function packageMap(s) {
  const lanes = s.edges.filter((e) => e.kind === "interconnect");
  const names = new Set(lanes.flatMap((e) => [e.source, e.target]));
  const dies = s.nodes.filter((r) => names.has(r.id));
  if (
    dies.length !== 2 ||
    s.nodes.length > 3 ||
    lanes.length > 3 ||
    lanes.some((l) => l.source !== lanes[0].source)
  )
    return genericMap(s);
  const from = dies.find((r) => r.id === lanes[0].source),
    to = dies.find((r) => r !== from);
  let joints = "";
  for (let i = 0; i < 30; i++) joints += `<circle cx="${133 + 20 * i}" cy="263" r="4" class="bump"/>`;
  return (
    shell("2.5D   /   跨裸片互连", "已声明方向 · 位序独立核验") +
    rect(100, 234, 650, 18, "carrier", 4) +
    joints +
    chip(from, 120, 100, 212, 124) +
    chip(to, 520, 100, 212, 124, "blue") +
    lanes
      .slice(0, 3)
      .map((l, i) => {
        const y = 145 + i * 34;
        return line(`M337 ${y}H510l-7 -5m7 5-7 5`, "wire") + label(424, y - 8, clip(l.label, 18), "monoLabel");
      })
      .join("") +
    label(424, 288, `${lanes.length} 条声明连接 · 反向需另行举证`, "dsub")
  );
}
function die(n, x, y, w, tone, alias) {
  const d = `M${x} ${y}h${w}l42 -27h-${w}Z`;
  let joints = "";
  for (let i = 15; i < w - 8; i += 16) joints += `<circle cx="${x + i}" cy="${y + 30}" r="2.7" class="bump"/>`;
  return nodeGroup(
    n,
    `<g class="${tone}">${joints}
  <path d="${d}" class="dieTop"/><path class="dieEdge" d="M${x + w} ${y}l42 -27v23l-42 27Z"/>
  ${rect(x, y, w, 23, "dieFace", 1)}${label(x + w / 2, y + 16, alias || n.label, "dieText")}
  ${line(`M${x + 40} ${y - 6}h36l19 -13h55m-55 13h24l12 -8h31`, "circuit")}
 </g>`,
  );
}
function stackMap(s) {
  const root = s.nodes.find(
    (n) => !s.edges.some((e) => e.target === n.id) && s.edges.filter((e) => e.source === n.id).length === 2,
  );
  const child = (n) => s.edges.filter((e) => e.source === n?.id).map((e) => s.nodes.find((v) => v.id === e.target));
  const mid = child(root);
  if (
    !root ||
    s.nodes.length !== 5 ||
    s.edges.length !== 4 ||
    mid.length !== 2 ||
    mid.some((n) => child(n).length !== 1) ||
    new Set([root, ...mid, ...mid.flatMap(child)]).size !== 5
  )
    return genericMap(s);
  let out =
    label(32, 27, "3D IC   /   堆叠构型", "frameTitle", "start") +
    label(813, 27, "声明层次 · 纵向访问关系", "frameNote", "end");
  let board = die(root, 133, 269, 541, "navy");
  for (const [i, n] of mid.entries()) {
    if (!n || !child(n)[0]) return genericMap(s);
    const x = 156 + i * 269;
    for (const k of [55, 165]) board += line(`M${x + k} 264V95`, "through");
    board += die(n, x, 177, 220, "blue") + die(child(n)[0], x, 85, 220, "teal");
  }
  for (const [i, name] of ["顶层", "中层", "底层"].entries()) {
    board += label(51, 98 + i * 92, name, "dsub", "start") + line(`M89 ${93 + i * 92}h38`, "relation");
  }
  return out + board + label(430, 324, "按层选择实例，核对可见端口、转接与回程", "dsub");
}
function hybridMap(s) {
  const n = s.nodes.filter((r) => r.id.includes("/"));
  if (n.length !== 4 || !s.edges.length) return genericMap(s);
  const ids = Array.from(new Set(s.edges.flatMap((e) => [e.source, e.target])));
  const ordered = ids.map((id) => n.find((k) => k.id === id));
  if (
    ordered.length !== 4 ||
    ordered.some((x) => !x) ||
    s.edges.map((e) => `${ids.indexOf(e.source)}>${ids.indexOf(e.target)}`).join(",") !== "0>1,1>2,2>3,3>1,1>0"
  )
    return genericMap(s);
  const pos = [
    [85, 91],
    [85, 198],
    [351, 198],
    [613, 198],
  ];
  const points = pos.map(([x, y]) => [x + 78, y + 36]);
  return (
    shell("HYBRID   /   跨层与横向访问", "按测试路径声明绘制") +
    s.edges
      .map((e, i) => {
        const [x, y] = points[ids.indexOf(e.source)],
          [xx, yy] = points[ids.indexOf(e.target)];
        return i < 3
          ? line(`M${x} ${y}L${xx} ${yy}`, "wire")
          : y === yy
            ? line(`M${x} ${y}V126H${xx + 24}V${yy}`, "relation")
            : line(`M${x + 23} ${y}L${xx + 23} ${yy}`, "relation");
      })
      .join("") +
    ordered.map((v, i) => chip(v, ...pos[i], 156, 74, i === 2 ? "blue" : "teal")).join("") +
    label(454, 115, "关联返回路径", "dsub") +
    label(429, 188, "前向激励", "dsub")
  );
}
// Keep the selected object visible. The expandable list retains all edges.
function localConnections(s) {
  const lookup = new Map(s.nodes.map((n) => [n.id, n]));
  const center = lookup.get(state.node || s.edges[0].source);
  const inputs = s.edges.filter((e) => e.target === center.id);
  const outputs = s.edges.filter((e) => e.source === center.id);
  let result =
    label(32, 28, "对象关系   /   声明方向", "frameTitle", "start") +
    label(827, 28, "每侧最多显示三条 · 全部连接见下方", "frameNote", "end");
  for (const [left, links] of [
    [true, inputs],
    [false, outputs],
  ]) {
    const x = left ? 26 : 644;
    const caption = left ? "指向当前对象" : "由当前对象引出";
    result += label(x + 95, 56, caption + "  " + links.length, "dsub");
    const shown = links.slice(0, 3);
    if (!shown.length) result += label(x + 95, 198, "无声明连接", "dsub");
    shown.forEach((edge, i) => {
      const y = 195 + (i - (shown.length - 1) / 2) * 89;
      const neighbor = lookup.get(left ? edge.source : edge.target);
      const d = left ? `M222 ${y} H273 V195 H323 l-7 -5 m7 5 l-7 5` : `M537 195 H587 V${y} H637 l-7 -5 m7 5 l-7 5`;
      result +=
        line(d) +
        chip(neighbor, x, y - 36, 190, 72, "blue") +
        label(left ? 273 : 587, y - 10, clip(edge.label || edge.kind, 11), "monoLabel");
    });
  }
  return result + label(430, 114, "当前对象", "dsub") + chip(center, 331, 150, 198, 90);
}
function genericMap(s) {
  if (!s.nodes.length) return label(430, 157, "暂无实例图，选择项目描述文件获取实际层次", "frameNote");
  if (s.edges.length) return localConnections(s);
  const start =
    Math.floor(
      Math.max(
        0,
        s.nodes.findIndex((n) => n.id === state.node),
      ) / 9,
    ) * 9;
  const rows = s.nodes.slice(start, start + 9);
  const width = 220,
    left = 45;
  return (
    label(
      35,
      23,
      "声明对象 " + (start + 1) + "–" + (start + rows.length) + " / " + s.nodes.length + " · 未声明对象间连线",
      "frameTitle",
      "start",
    ) +
    rows
      .map((n, i) => chip(n, left + (i % 3) * 275, 50 + Math.floor(i / 3) * 98, width, 73, i % 2 ? "blue" : "teal"))
      .join("")
  );
}
function allConnections(s) {
  if (!s.edges.length) return "";
  const list = state.node ? s.edges.filter((e) => e.source === state.node || e.target === state.node) : s.edges;
  const jump = (id) => `<button class="link" data-node="${esc(id)}">${esc(id)}</button>`;
  return `<details class="connectionList"><summary>${state.node ? "相关" : "全部"}连接 · ${list.length}</summary><div>${list
    .map((e) => `<div>${jump(e.source)}<span>→ ${esc(e.label || e.kind)} →</span>${jump(e.target)}</div>`)
    .join("")}</div></details>`;
}
function mapView() {
  const s = current();
  const maps = {
    ssn: ssnMap,
    tam: tamMap,
    stack: stackMap,
    chiplet: packageMap,
    flat: singleMap,
    hybrid: hybridMap,
  };
  const body = has(maps, s.kind) ? maps[s.kind](s) : genericMap(s);
  const active = state.node || "";
  return `<div class="drawingSurface"><div class="svgPan" id="pan">
 <svg id="mapSvg" width="${state.zoom * 100}%" viewBox="0 0 860 344" role="group" aria-label="项目架构图">${body}</svg></div>
 <div class="zoomControls"><button aria-label="缩小" data-zoom="-">${icon("minus", 14)}</button><button aria-label="适配" data-zoom="0">${Math.round(state.zoom * 100)}%</button><button aria-label="放大" data-zoom="+">${icon("plus", 14)}</button></div>
 </div>${
   s.nodes.length
     ? `<div class="nodeBar"><label>查看对象 <select id="nodeChoice" aria-label="按名称定位实例"><option value="">全部实例</option>${s.nodes.map((n) => `<option value="${esc(n.id)}" ${n.id === active ? "selected" : ""}>${esc(n.id)}</option>`).join("")}</select></label>
 <span>${s.nodes.length} 个对象 · 关系示意</span></div>`
     : ""
 }${allConnections(s)}`;
}
function stepsView() {
  const s = current(),
    stages = s.stages;
  if (!stages.length) return '<p class="emptyBlock">缺少工程阶段。请绑定对应项目描述文件。</p>';
  return `<div class="stepHeader"><span>阶段</span><span>直接依赖</span><span>状态</span></div><div class="stepRows">
 ${stages
   .map(
     (r) => `<button class="stepRow ${r.id === state.stage ? "selectedStep" : ""}" data-stage="${esc(r.id)}">
 <span>${esc(r.id)}</span><span>${r.needs.length ? "← " + esc(r.needs.join(", ")) : "起始输入"}</span><span><i class="dot ${r.state}"></i>${states[r.state]}</span></button>`,
   )
   .join("")}</div>`;
}
function zoomMap(dir) {
  const pan = byId("pan");
  state.zoom = dir === "0" ? 1 : Math.max(0.75, Math.min(2.5, state.zoom + (dir === "+" ? 0.25 : -0.25)));
  const svg = byId("mapSvg");
  svg.style.setProperty("--zoom", state.zoom);
  svg.setAttribute("width", state.zoom * 100 + "%");
  document.querySelector('[data-zoom="0"]').textContent = Math.round(state.zoom * 100) + "%";
  pan.scrollTo((pan.scrollWidth - pan.clientWidth) / 2, (pan.scrollHeight - pan.clientHeight) / 2);
}
function selectNode(id) {
  const s = current(),
    n = s.nodes.find((r) => r.id === id);
  state.node = id || null;
  state.stage = null;
  setRoute(n ? n.recommended : choose(s).key);
  draw();
  if (id) focusResult();
}
function selectStage(id) {
  const row = current().stages.find((x) => x.id === id);
  if (!row) return;
  state.stage = id;
  state.node = null;
  setRoute(row.recommended);
  draw();
  focusResult();
}
