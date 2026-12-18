// These are code boundaries and authority, not a list of installed services.
const layers = {
  host: {
    name: "Agent 宿主",
    caption: "Codex  /  Pi",
    tone: "blue",
    why: "宿主处理对话、模型选择、工具调用和会话。内网有获准的 Qwen 兼容 API 时可先接 Pi。已有合规 Codex 环境时，直接接入相同的 DFT 工具。",
    input: "工程师提出的任务、获准模型和项目 Skill。",
    output: "向本地 MCP 查询，形成带证据编号的解释和复验步骤。",
    limit: "模型无作业批准权。宿主自带的文件、终端、联网与会话留存能力要另行限制。",
  },
  skill: {
    name: "项目技能",
    caption: "Agent Skills",
    tone: "blue",
    why: "告诉不同宿主怎样提取问题、何时查证据、何时报告信息不足。更新共用 Skill 即可同步 DFT 方法。",
    input: "项目内的 .agents/skills/tessent-dft-assistant/SKILL.md。",
    output: "先选任务，再取证和给出反证条件的工作顺序。",
    limit: "提示词只指导推理。权限由工具和站点环境强制执行。",
  },
  mcp: {
    name: "只读工具",
    caption: "MCP  /  stdio",
    tone: "teal",
    why: "把同一份工程能力提供给多个 Agent。首次建议使用 dft_recommend，按需调用已授权的计划、日志和交付查询。",
    input: "绑定的项目描述、可选日志或运行目录、有效的站点及项目字段授权。",
    output: "与授权字段相交的结构化结果，经本机标准输入输出返回。",
    limit: "没有执行、批准或改写工程的 MCP 方法。授权到期后必须重新核准。",
  },
  local: {
    name: "离线入口",
    caption: "HTML  /  CLI",
    tone: "teal",
    why: "没有模型、隔离网或只想快速定位问题时，使用工作台和本地命令。先看项目范围，按对象或症状选择功能。",
    input: "只读工程资料，或明确导入的新快照。",
    output: "逻辑关系、待核事项、可复制的检查命令与复核单。",
    limit: "页面无网络和命令执行能力。工程变化后重新生成快照。",
  },
  engine: {
    name: "DFT 分析核心",
    caption: "Python  /  dft.pyz",
    tone: "teal",
    why: "让不同模型共享可重算的工程判断。区分核定义与实例、计划与实跑、首次错配与首次分歧、核级提交与上层接收。",
    input: "项目范围、依赖、工具报告、证据清单和版本摘要。",
    output: "规则建议、已观察事实、证据缺口、反例与复验条件。",
    limit: "只根据已知材料给出判断。可选的 API 复核需预览和确认，模型意见不能替代原生工具结果。",
  },
  wave: {
    name: "证据读取",
    caption: "日志  /  波形",
    tone: "teal",
    why: "DRC 先核对实际规则和模式。仿真错配可沿扫描链、采样边沿和组合路径回溯。",
    input: "报告和回执，或受支持的网表、清单与 VCD / FST。波形后端使用可选 Python 3.10 或 3.11 环境。",
    output: "日志摘要、Wellen 或 Wave MCP 观测、候选解释与可推翻条件。",
    limit: "证据缺口保留未知。单条路径不代表全芯片，合成波形不证明项目发生了毛刺。",
  },
  gate: {
    name: "现场审批",
    caption: "工程师  /  策略",
    tone: "amber",
    why: "工程师核对作业范围、工具版本、工作副本、输入摘要和资源边界，按站点流程作出决定。",
    input: "经审阅的计划和受保护的现场策略。",
    output: "仅对特定范围、版本和有效期生效的授权。",
    limit: "需要在可信环境办理。技能、截图、MCP 结果和模型文本不能用作批准凭据。",
  },
  rust: {
    name: "作业监督器",
    caption: "Rust  /  supervisor",
    tone: "amber",
    why: "执行与交互分离。只有配套的 Rust 监督器可以沿 Harness 的执行路径启动获准任务。",
    input: "有效批准、匹配的计划、工具、输入与受控副本。",
    output: "按依赖调度的工具调用、原生退出状态和可追溯运行记录。",
    limit: "授权缺失、摘要变化或执行环境不匹配时停止。监督器不替工程师作签核决定。",
  },
  tools: {
    name: "原生工具",
    caption: "Tessent  /  仿真",
    tone: "amber",
    why: "真实 DRC、ATPG、重定向、仿真等工序在现场已许可的 EDA 环境中完成。",
    input: "与获准工程副本和运行配置一致的输入。",
    output: "原生报告、图样、仿真结果及退出证据，交由分析核心复核。",
    limit: "发行包不提供商业工具或许可证。缺证时保留未完成状态。",
  },
};
function layerChip(key, x, y, w = 201, h = 76) {
  const l = layers[key],
    active = key === state.layer;
  return `<g class="hardware ${l.tone} ${active ? "active" : ""}" data-layer="${key}" tabindex="0" role="button" aria-label="${l.name}" aria-pressed="${active}">
  ${rect(x, y + 3, w, h, "componentShadow", 9)}${rect(x, y, w, h, "component", 9)}
  ${label(x + w / 2, y + 31, l.name, "archTitle")}${label(x + w / 2, y + 55, l.caption, "archSub")}
  ${active ? rect(x - 5, y - 5, w + 10, h + 10, "highlight", 12) : ""}</g>`;
}
function selectLayer(key) {
  if (!has(layers, key)) return;
  state.layer = key;
  draw();
  if (innerWidth < 970) byId("layerDetail").focus();
}
function agentFigure() {
  return `<svg id="archSvg" viewBox="0 0 860 529" role="group" aria-label="DFT Harness 分层与授权路径。选择任一模块查看权限。">
 ${rect(20, 14, 820, 301, "archZone", 13)}
 ${label(43, 47, "01    工程分析", "frameTitle", "start")}${label(816, 47, "可替换宿主 · 共用本地工具", "frameNote", "end")}
 ${line("M329 108H255l9 -6m-9 6 9 6 M154 148V196l-6 -9m6 9 6 -9 M706 150V173H430V196l-6 -9m6 9 6 -9 M255 239H321l-9 -6m9 6-9 6 M603 239H536l9 -6m-9 6 9 6", "wire")}
 ${layerChip("host", 53, 70)}${layerChip("skill", 329, 70)}${layerChip("local", 606, 70)}
 ${layerChip("mcp", 53, 201)}${layerChip("engine", 329, 201)}${layerChip("wave", 606, 201)}
 ${rect(20, 334, 820, 177, "archExecution", 13)}
 ${label(43, 371, "02    受控执行", "frameTitle", "start")}${label(816, 371, "人工批准 · 本地副本", "frameNote", "end")}
 ${line("M256 433H321l-9 -6m9 6-9 6 M531 433H598l-9 -6m9 6-9 6", "executionWire")}
 ${line("M612 395V281l-6 9m6 -9 6 9 M429 282V325H233V390l-6 -9m6 9 6 -9", "receiptWire")}
 ${layerChip("gate", 53, 395)}${layerChip("rust", 329, 395)}${layerChip("tools", 606, 395)}
 </svg>`;
}
function agentView() {
  const l = layers[state.layer];
  return `<div class="sectionIntro"><div><h1>Agent 架构</h1><p>点选模块查看输入、输出和权限。架构图说明职责，连接状态以本机检查为准。</p></div>
 <span class="badge blue">可替换宿主</span></div>
 <div class="boardLayout"><div class="left"><section class="panel drawing">
 <div class="panelTitle"><h2>${icon("grid")} 模块与数据流</h2><label class="selectLine">定位<select id="layerChoice" aria-label="查看架构模块">
 ${Object.entries(layers)
   .map(([id, item]) => `<option value="${id}" ${state.layer === id ? "selected" : ""}>${item.name}</option>`)
   .join("")}</select></label></div>
 <div class="drawingSurface svgPan">${agentFigure()}</div>
 <div class="archLegend"><span>工程查询与数据</span><span>人工复核与回执</span><span>批准后执行</span></div>
 </section>
 <section class="panel chooseHost"><div class="panelTitle"><h2>如何选择入口</h2></div>
 <div class="hosts"><div><h3>本地工作台</h3><p>没有模型或需要快速核对数据时，直接查架构、证据和检查步骤。</p></div>
 <div><h3>Codex</h3><p>团队已有获准环境时，复用客户端与项目级 Skill，连接只读 MCP。</p></div>
 <div><h3>Pi + 内网模型</h3><p>站点提供兼容 API 时，用 Pi 接入 Qwen 等获准模型，保持相同查询工具。</p></div></div></section></div>
 <aside class="panel inspector" id="layerDetail" tabindex="-1">
 <div class="eyebrow">${icon("layers")} 模块详情 <span>${l.caption}</span></div><h2>${l.name}</h2><p class="lede">${l.why}</p>
 <div class="actionBody"><h3>输入</h3><p>${l.input}</p><h3>输出</h3><p>${l.output}</p><div class="noticeSmall">${icon("alert", 16)}<span>${l.limit}</span></div></div>
 <div class="connectGuide"><h3>试用两个宿主</h3><p>在解压目录生成独立的合成示例。检查 HOSTS.md 和配置后，任选一个客户端。</p>
 <pre>python3.9 -IB dft.pyz connect --example --out dft-lab</pre>
 <p class="micro">此操作无需模型凭据，不修改全局配置。现场工程须使用专门的披露授权。</p></div></aside>
 </div>`;
}
