# 复验 DFT Harness 离线工作台

从源码根目录运行。默认使用自行构造的合成输入和隔离的临时目录。以下命令不启动商业 EDA 作业。`LAB` 是新目录。请保持 Python 断言开启。

## 1　构建与核心工程测试

在 Linux x86_64 上准备 Python 3.9、Rust 1.88、锁定的 Cargo 依赖和标准编译环境。`supervisor` 的 debug 构建只用于本地受控测试，发行必须用 release。

```sh
LAB="$(mktemp -d)"
export LAB
cargo fmt --manifest-path supervisor/Cargo.toml --check
cargo build --locked --manifest-path supervisor/Cargo.toml
cargo test --locked --manifest-path supervisor/Cargo.toml
cargo clippy --locked --manifest-path supervisor/Cargo.toml --all-targets -- -D warnings
cargo build --locked --release --manifest-path supervisor/Cargo.toml
python3.9 -B harness/build.py --engine supervisor/target/release/dft-supervisor --out "$LAB/install"
(cd "$LAB/install" && sha256sum -c SHA256SUMS && python3.9 -IB dft.pyz doctor)
(cd harness && python3.9 -EsB -m unittest tests.console.test_workbench tests.console.test_navigator tests.advice.test_host_setup tests.owner.test_owner_budget tests.owner.test_owner_release tests.project.test_project_scope tests.runs.test_attempts tests.owner.test_owner_changes tests.runs.test_run_binding)
```

通用回归从独立源码根目录运行 `make test`，按环境报告跳过项。仅当需要检查自己的工程描述时运行下面的命令。`SITE` 是包含 `dft.project.json` 的已授权绝对目录。此检查只读规划，不导出工程。

```sh
make test-site DFT_TEST_SITE="$SITE" PYTHON=/usr/bin/python3.9
```

## 2　安装目录的页面

浏览器测试需要 Node.js、`playwright-core`、`@sparticuz/chromium` 和中文字体。此次使用 Node.js 26.13.1、Playwright Core 1.40.1 和 Chromium 包 119.0.2。仅在隔离测试机上使用测试用浏览器，输入固定的本地网页。可以用 `DFT_CHROME` 指向经批准的 Chromium 二进制。已安装包放在模块搜索路径中，独立安装时指定 `NODE_PATH`。发行页面不依赖这些开发工具。

```sh
export UI="$LAB/ui"
mkdir "$UI"
cp "$LAB/install/workbench.html" "$UI/"
(cd "$LAB/install" && python3.9 -IB dft.pyz workbench -p examples/tam.json --format json --out "$UI/project.json")
node harness/webtest/workbench.cjs
```

`test_navigator.SCOPED_QUERIES` 同时驱动 Python 推荐和浏览器下载结果。检查阶段补零、目标不存在、同名歧义、层次路径和跨对象隔离。`test_attempts` 与 `test_run_binding` 使用临时原生格式记录，核对尝试范围、输入摘要和历史结果在当前项目的适用性。

脚本核对六个项目、较大装配的端点与相邻关系、搜索和选型、展示命令与传给剪贴板的值、阶段切换、三种波形输入、异常快照、复核单和键盘操作。测试中拦截并统计 HTTP 请求，若有请求或页面错误就失败。截图保存在 `UI` 目录。

## 3　宿主协议

已安装 Codex 和 Pi 时可以指定两个绝对路径，或从 PATH 查找。脚本只对临时主目录内的合成项目配置测试信任。Codex 通过 app-server 直接调用。Pi 使用本地回环服务模拟含工具调用的 Chat Completions 响应。回环端口由系统分配。断言真实客户端取得相同证据，同时检查 Skill、工具列表和调用参数。

```sh
TMPDIR="$LAB" python3.9 -IB harness/webtest/clients.py "$LAB/install/dft.pyz"
```

客户端版本与命令用法见 `harness/HOSTS.md`、`harness/VALIDATION.md`。该测试不需要真实密钥或模型，不证明模型的推理质量。

## 4　可选波形集成

用 `harness/integrations/wave-mcp/DEBUG.md` 说明的方式准备独立 Python 3.10 或 3.11 环境、已锁定的波形库以及受信任的 `vcd2fst`。`WAVE_PY` 和 `VCD2FST_BIN` 均为绝对路径。

```sh
export VCD2FST_BIN
(cd harness/integrations/wave-mcp && "$WAVE_PY" -IB -m unittest discover -s . -p 'test_*.py')
"$WAVE_PY" -IB harness/webtest/replay.py "$LAB/install" --out "$LAB/verification"
```

最后一条重新双读安装包内 12 个首错、2 个 C27、6 个 X 传播实验，对照导出的数据与工作台内置观测，并试用三项只读 MCP 查询。只在临时目录对合成的 flat 工程使用短期示例授权。输出含诊断 JSON 和合成案例，可在工作台波形页手动导入。授权到期不自动续期。
