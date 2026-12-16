// Run with playwright-core and a locally installed Chromium. No network is used.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { execFileSync } = require("node:child_process");
const { pathToFileURL } = require("node:url");
const pw = require("playwright-core");
const chrome = require("@sparticuz/chromium");

(async () => {
  const browser = await pw.chromium.launch({
    args: chrome.args,
    executablePath: process.env.DFT_CHROME || (await chrome.executablePath()),
    headless: true,
  });
  const base = process.env.UI || process.cwd();
  const file = (name) => path.join(base, name);
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 970 }, acceptDownloads: true });
    const errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (e) => {
      if (e.type() === "error") errors.push(e.text());
    });
    await page.route(/^https?:/, (r) => {
      requests.push(r.request().url());
      r.abort();
    });
    page.setDefaultTimeout(4000);
    const click = (sel) => page.locator(sel).first().click();
    const txt = (sel) => page.locator(sel).first().innerText();
    const shot = async (name) => {
      await page.waitForTimeout(80);
      await page.screenshot({ path: file(name + ".png"), fullPage: true });
    };
    const fits = async () =>
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    const active = () => page.locator("#app").getAttribute("data-route");
    await page.goto(pathToFileURL(file("workbench.html")).href);
    assert.equal(await page.locator("#project option").count(), 6);
    assert.equal(await active(), "c27");
    assert.match(await txt("#advice .finding"), /3 个负载/);
    await shot("board");
    // Verify both the displayed command and the value passed to the browser's clipboard API.
    await page.evaluate(() => {
      Object.defineProperty(navigator, "clipboard", {
        value: {
          writeText: async (text) => {
            window.copiedCommand = text;
          },
        },
      });
    });
    await click("#methods summary");
    await click("#methods [data-copy]");
    assert.equal(await page.evaluate(() => window.copiedCommand), await txt("#methods code"));
    assert.match(await txt("#methods code"), /debug "\$LOG"/);
    await click('[data-node="FIR_2"]');
    assert.match(await txt("#selection"), /FIR_2/);
    await page.locator("#query").fill("覆盖率低怎么办");
    await page.locator("#query").press("Enter");
    assert.equal(await active(), "coverage");
    assert.match(await txt("main"), /91.25/);
    await click('[data-show="steps"]');
    await click('[data-stage="fir.transition"]');
    assert.match(await txt("#selection"), /fir.transition/);
    assert.match(await txt("#advice .finding"), /fir\.transition/);
    await shot("steps");
    const scenario = ["c27", "atpg", "access", "interconnect", "receipt", "retarget"];
    for (const i of [1, 2, 3, 4, 5, 0]) {
      await page.selectOption("#project", String(i));
      assert.equal(await active(), scenario[i]);
      if (i !== 0) assert.doesNotMatch(await txt("main"), /91.25/);
      if (i === 2) assert.match(await txt("main"), /选择 2/);
      if (i === 4) {
        assert.match(await txt("main"), /12/);
        assert.match(await txt(".scopeHead"), /合成/);
      }
      await fits();
      await shot("case-" + i);
      if (i === 2) {
        await click('[data-node="top/FIR_1"]');
        assert.match(await txt("#advice .finding"), /FIR_1/);
        assert.doesNotMatch(await txt("#advice .actionBody"), /p2/);
        assert.match(await txt("#advice .warning.danger"), /FIR_2/);
        const pending = page.waitForEvent("download");
        await click("#export");
        const scope = JSON.parse(fs.readFileSync(await (await pending).path(), "utf8"));
        assert.doesNotMatch(JSON.stringify(scope.evidence), /FIR_2/);
        assert.match(JSON.stringify(scope.blockers), /FIR_2/);
        await click('[data-node="top/FIR_2"]');
        assert.match(await txt("#advice .actionBody"), /p2/);
      }
      if (i === 4) {
        await page.locator("#query").fill("第 12 步");
        await page.locator("#query").press("Enter");
        assert.equal(await active(), "receipt");
        assert.match(await txt("#advice .finding"), /12/);
      }
    }
    await click('[data-wave-demo="drc-overlap"]');
    assert.match(await txt(".waveInfo"), /1045/);
    await click('[data-time="1053"]');
    assert.match(await txt("#cursorDiff"), /q 0 \/ 1/i);
    await shot("reset");
    await page.selectOption("#wavecase", "x-multi");
    assert.match(await txt(".waveInfo"), /候选来源 · 2/);
    await shot("xtrace");
    await page.selectOption("#wavecase", "x-masked");
    assert.match(await txt(".waveInfo"), /窗口内未见 X/);
    const options = await page.locator("#wavecase option").evaluateAll((opts) => opts.map((o) => o.value));
    for (const key of options) {
      await page.selectOption("#wavecase", key);
      assert.ok(await page.locator("#waveplot").count(), key);
    }
    await click('[data-tab="catalog"]');
    const catalog = JSON.parse(fs.readFileSync(path.join(__dirname, "../workbench/functions.json"), "utf8"));
    const picks = await page.locator("[data-pick]").evaluateAll((nodes) => nodes.map((n) => n.dataset.pick));
    assert.deepEqual(picks.sort(), Object.keys(catalog).sort());
    await click('[data-pick="edt"]');
    await page.selectOption("#compare", "scan");
    assert.match(await txt("#comparePanel"), /扫描链/);
    await shot("picker");
    await click('[data-tab="waves"]');
    assert.equal(await page.locator("#wavecase option").count(), 20);
    await page.selectOption("#wavecase", "clock");
    await page.locator("#cursor").fill("200");
    assert.match(await txt("#waveState"), /200/);
    await shot("signals");
    await page.locator("#waveplot").click({ position: { x: 354, y: 50 } });
    assert.notEqual(await page.inputValue("#cursor"), "200");
    await click('[data-time="309"]');
    assert.match(await txt("#cursorDiff"), /so 0 \/ 1/);
    await page.locator("#reference").uncheck();
    assert.equal(await page.locator(".refTrace").count(), 0);
    await page.selectOption("#wavecase", "timing");
    assert.match(await txt("main"), /实测 3 ps/);
    await page.selectOption("#wavecase", "min");
    assert.ok(await page.locator("#reference").isDisabled());
    await click('[data-tab="agent"]');
    await click('[data-layer="host"]');
    assert.match(await txt("#layerDetail"), /Codex/);
    assert.match(await txt("#layerDetail"), /Pi/);
    await click('[data-layer="rust"]');
    assert.match(await txt("#layerDetail"), /授权|批准/);
    await shot("architecture");
    await click('[data-tab="board"]');
    const download = page.waitForEvent("download");
    await click("#export");
    const d = await download;
    const out = JSON.parse(fs.readFileSync(await d.path(), "utf8"));
    assert.equal(out.execution_authorized, false);
    assert.equal(out.signoff_granted, false);
    const load = (content) =>
      page.setInputFiles("#import", {
        name: "input.json",
        mimeType: "application/json",
        buffer: Buffer.from(content),
      });
    const myJson = JSON.parse(fs.readFileSync(file("project.json"), "utf8"));
    const projectLoaded = (hasText) =>
      page.locator("#project option:only-child").filter({ hasText }).waitFor({ state: "attached" });
    const shipped = await page.evaluate(
      () => JSON.parse(document.getElementById("dataset").textContent).projects,
    );
    for (const [i, project] of shipped.entries()) {
      await load(JSON.stringify({ ...myJson, projects: [project] }));
      // Fabricated progress is visible in the demo, never an imported project result.
      if (project.kind === "ssn" || project.kind === "stack") {
        await page.locator("#notice").filter({ hasText: "无法导入" }).waitFor();
        assert.equal(await page.locator("#project option").count(), i === 0 ? shipped.length : 1);
        if (i !== 0) assert.equal(await active(), scenario[i - 1]);
        continue;
      }
      await projectLoaded(project.title);
      assert.equal(await active(), scenario[i]);
      assert.equal(await page.locator("[data-wave-demo]").count(), 0);
    }
    // Generate an actual current-vs-native binding after changing one external input.
    const stale = JSON.parse(
      execFileSync(
        process.env.PYTHON || "python3.9",
        [
          "-B",
          "-c",
          [
            "from tests.runs.test_run_binding import fixture, TemporaryDirectory, Path, project_scene",
            "import json",
            "with TemporaryDirectory() as tmp:",
            "    profile, run, _, net = fixture(Path(tmp).resolve(), True)",
            "    net.write_text('module changed; endmodule')",
            "    print(json.dumps(project_scene(profile, run_dir=run)))",
          ].join("\n"),
        ],
        { cwd: path.join(__dirname, ".."), encoding: "utf8" },
      ),
    );
    await load(JSON.stringify({ ...myJson, projects: [stale] }));
    await projectLoaded(stale.title);
    assert.match(await txt(".scopeHead"), /输入待核对.*inspect/);
    assert.equal(await page.locator(".unit.UNVERIFIED").count(), 1);
    await load(JSON.stringify({ ...myJson, projects: [shipped[5]] }));
    await projectLoaded(shipped[5].title);
    const invalidCounts = JSON.parse(JSON.stringify(myJson));
    invalidCounts.projects[0].counts.full_flow = true;
    await load(JSON.stringify(invalidCounts));
    await page.locator("#notice").filter({ hasText: "无法导入" }).waitFor();
    assert.equal(await active(), "retarget");

    const narrowed = JSON.parse(JSON.stringify(myJson));
    narrowed.projects[0].requested_stages = ["retarget.FIR_1"];
    narrowed.projects[0].requested_target = "retarget.FIR_1";
    await load(JSON.stringify(narrowed));
    await projectLoaded(narrowed.projects[0].title);
    assert.match(await txt(".scopeHead"), /本次目标.*retarget\.FIR_1/);
    assert.match(await txt("main"), /FIR_2/);
    const untrusted = JSON.parse(JSON.stringify(myJson));
    untrusted.projects[0].archive = { passed: 13, script_mismatches: ["foreign"] };
    await load(JSON.stringify(untrusted));
    await page.locator("#notice").filter({ hasText: "无法导入" }).waitFor();

    const many = JSON.parse(JSON.stringify(myJson));
    const group = many.projects[0];
    group.kind = "chiplet";
    group.title = "Larger assembly";
    for (let i = 3; i < 18; ++i)
      group.nodes.push({
        id: "pkg/die_" + i,
        label: "die_" + i,
        definition: "chiplet",
        controls: [],
        routes: ["interconnect"],
        recommended: "interconnect",
      });
    for (let i = 4; i < 18; ++i)
      group.edges.push({
        source: "pkg/die_" + (i - 1),
        target: "pkg/die_" + i,
        label: "lane_" + i,
        kind: "interconnect",
      });
    await load(JSON.stringify(many));
    await projectLoaded("Larger assembly");
    await page.selectOption("#nodeChoice", "pkg/die_16");
    assert.equal(await page.locator('#mapSvg [data-node="pkg/die_16"].active').count(), 1);
    assert.match(await page.locator("#mapSvg").textContent(), /lane_17/);
    assert.match(await page.locator("#mapSvg").textContent(), /lane_16/);
    await shot("larger");
    await click('[data-node="pkg/die_17"]');
    assert.match(await txt("#selection"), /die_17/);
    assert.equal(await active(), "interconnect");
    myJson.projects[0].title = '<img src="https://invalid.invalid/" onerror="window.pwned=1">';
    myJson.projects[0].nodes[0].id = 'obj" onclick=alert(1) x="';
    myJson.projects[0].facts[0].secret = "untrusted-metadata";
    await load(JSON.stringify(myJson));
    await projectLoaded("<img");
    assert.equal(await page.locator("img").count(), 0);
    assert.equal(await page.evaluate(() => window.pwned), undefined);
    assert.equal(await active(), "access");
    assert.doesNotMatch(await txt("main"), /91.25/);
    const saved = page.waitForEvent("download");
    await click("#export");
    assert.doesNotMatch(fs.readFileSync(await (await saved).path(), "utf8"), /untrusted-metadata/);
    await click('[data-tab="waves"]');
    assert.equal(await page.locator("#wavecase option").count(), 0);
    const waves = JSON.parse(fs.readFileSync(path.join(__dirname, "../workbench/waves.json"), "utf8"));
    const input = {
      ...waves.cases.clock,
      window_ps: [15, 350],
      observation: "CANDIDATES",
      target: "/so",
      target_levels_ps: waves.cases.clock.rows.at(-1)[2],
      reference_levels_ps: waves.good.at(-1)[2],
    };
    const waveform = (obj) =>
      page.setInputFiles("#waveFile", {
        name: "wave.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(obj)),
      });
    await waveform(input);
    await page.waitForSelector("#waveplot");
    assert.equal(await page.locator(".signal").count(), 1);
    assert.match(await txt("#cursorDiff"), /so 0 \/ 1/);
    await waveform({
      ...input,
      target_levels_ps: [
        [15, "0"],
        [12, "1"],
      ],
    });
    await page.locator("#notice").filter({ hasText: "无法导入波形" }).waitFor();
    assert.equal(await page.locator(".signal").count(), 1);
    await click("#waveClear");
    assert.equal(await page.locator("#waveplot").count(), 0);
    await waveform(waves.drc["drc-overlap"].raw);
    await page.waitForSelector("#waveplot");
    assert.equal(await page.locator(".signal").count(), 4);
    assert.match(await txt(".waveInfo"), /1053/);
    await waveform(waves.xtrace["x-single"].raw);
    await page.waitForSelector(".waveInfo .xCandidate");
    assert.match(await txt(".waveInfo"), /515/);
    assert.equal(await page.locator(".signal").count(), 1);
    await click('[data-tab="board"]');
    assert.equal(await page.locator("[data-wave-demo]").count(), 0);
    await load('{"schema":1,"projects":[]}');
    await page.locator("#notice").filter({ hasText: "无法导入" }).waitFor();
    assert.equal(await active(), "access");
    await page.reload();
    const [cases, scoped] = JSON.parse(
      execFileSync(
        process.env.PYTHON || "python3.9",
        [
          "-B",
          "-c",
          "from tests.console.test_navigator import QUESTIONS, SCOPED_QUERIES; import json; print(json.dumps([QUESTIONS, SCOPED_QUERIES]))",
        ],
        { cwd: path.join(__dirname, ".."), encoding: "utf8" },
      ),
    );
    for (const [index, query, stage, object, ids, issue] of scoped) {
      // Pace repeated downloads so the browser does not throttle this batch.
      await page.waitForTimeout(150);
      if ((await page.inputValue("#project")) !== String(index))
        await page.selectOption("#project", String(index));
      await page.locator("#query").fill(query);
      await page.locator("#query").press("Enter");
      const saved = page.waitForEvent("download");
      await click("#export");
      const form = JSON.parse(fs.readFileSync(await (await saved).path(), "utf8"));
      assert.deepEqual([form.stage, form.object], [stage, object], query);
      assert.deepEqual(
        form.evidence.map((x) => x.id),
        ids,
        query,
      );
      assert.equal(form.scope_issue || null, issue, query);
      if (issue) {
        assert.match(await txt("#advice"), issue === "not_found" ? /未找到/ : /多个/);
        assert.equal(await page.locator(".matrix tbody th, #advice .finding").count(), 0);
        assert.doesNotMatch(form.action, /p2/);
      }
    }
    await click('[data-stage="retarget.FIR_2"]');
    assert.match(await txt("#advice"), /p2/);
    await page.selectOption("#project", "0");
    for (const [query, key, needle] of [
      ["CTRL_1 的 ATPG 覆盖率", "coverage", "91.25"],
      ["fir.stuck 的覆盖率", "coverage", "91.25"],
      ["fir.transition", "coverage", "fir.stuck"],
    ]) {
      await page.locator("#query").fill(query);
      await page.locator("#query").press("Enter");
      assert.equal(await active(), key);
      assert.ok(!(await txt("#advice")).includes(needle));
      assert.ok(!(await txt(".evidence")).includes(needle));
    }
    await page.reload();
    for (const [query, key] of Object.entries(cases)) {
      await page.evaluate((q) => {
        document.getElementById("query").value = q;
        document.getElementById("search").requestSubmit();
      }, query);
      assert.equal(await active(), key, query);
    }
    await page.selectOption("#project", "1");
    await page.selectOption("#project", "0");
    await page.selectOption("#nodeChoice", "FIR_2");
    assert.match(await txt("#selection"), /FIR_2/);
    await click("#allEvidence");
    await click('[data-ref="E3"][data-from-evidence="c27"]');
    assert.match(await txt("#advice .finding"), /fir\.scan/);
    await page.reload();
    await page.setViewportSize({ width: 390, height: 861 });
    for (const tab of ["board", "catalog", "waves", "agent"]) {
      await click('[data-tab="' + tab + '"]');
      await fits();
      await shot("mobile-" + tab);
    }
    await page.setViewportSize({ width: 768, height: 980 });
    await click('[data-tab="board"]');
    await fits();
    await page.locator('[data-node="FIR_1"]').first().focus();
    await page.keyboard.press("Enter");
    assert.match(await txt("#selection"), /FIR_1/);
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, []);
    console.log(
      "Six designs, selection, navigation, recommendations, waveform, diagrams, export, safe import, keyboard and responsive checks passed",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
