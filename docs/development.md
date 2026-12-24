# DFT Harness 开发与部署

[English overview](../README.md) · [中文首页](../README.zh-CN.md) · [代码架构](../ARCHITECTURE.md) · [验证范围](../harness/VALIDATION.md)

## 安装与离线部署

| 需要的能力 | 安装方式 | 依赖 |
| --- | --- | --- |
| CLI、TUI、日志检查、流程草稿、内置演示 | `./install.sh --offline` 或直接运行 `./dft` | Linux、Python 3.9+。根目录 `requirements.txt` 记录基础环境，无第三方 Python 包 |
| Python 虚拟环境内的 CLI | `python -m pip install .` 或离线安装下面的 wheel | 源码构建需要 setuptools 与 wheel。已构建的基础 wheel 无外部依赖 |
| 原生图形窗口 | `dft gui` | 对应解释器的 Tkinter 和可用的 X11 显示 |
| 解析原始波形 | `DFT_PYTHON=python3.10 ./install.sh --wave` | CPython 3.10 或 3.11、venv、pip。3.10 使用独立锁定文件，Wave MCP 读取 VCD 另需 GTKWave 的 `vcd2fst` |
| 受控执行 | 从预编译 Linux x86_64 包运行 `./install.sh --offline` 或源码构建配套安装 | 站点提供 `/usr/bin/python3.9`、审批策略、工具和许可 |

安装脚本默认写入 `~/.local/lib/dft-harness` 并创建 `~/.local/bin/dft`。请把 `~/.local/bin` 加入 PATH。安装前可选 `--prefix "$HOME/tools/dft-v1"`，新入口在该目录的 `bin/dft`。已有目标会保留。切换版本时使用新的前缀并调整 PATH。安装时选定的 Python 解释器需持续可用，运行时的 `DFT_PYTHON` 会覆盖它。源码版和基础 wheel 的 `pair_compatible` 为 false 属于预期。`dft doctor` 只检查可发现的组件，不启动 EDA 或连接模型。

### 准备离线波形依赖

有网机器和目标机应使用相同的 Linux 架构、兼容的 glibc 和 CPython 3.10 或 3.11。在源码根目录运行下列命令。根目录 `requirements-wave.txt` 引用原有的[哈希锁定文件](../harness/integrations/wave-mcp/requirements.txt)，包含验证过的两种读取器和 HDL 解析器。

```sh
python3.10 -m pip download --require-hashes --only-binary=:all: \
  -r requirements-wave.txt -d wheels
```

将源码和 `wheels/` 复制到目标机。若使用预编译安装包，请在下载时把 `-r requirements-wave.txt` 改成 `-r console/requirements.txt`。在目标机的源码或解压目录执行以下命令。

```sh
DFT_PYTHON=python3.10 ./install.sh --wave --offline --wheelhouse ./wheels \
  --prefix "$HOME/tools/dft-wave"
"$HOME/tools/dft-wave/bin/dft" doctor
```

如需手动安装，已激活的虚拟环境可执行 `python -m pip install --no-index ./dft_harness-0.2.0-py3-none-any.whl`。联网时也可用 `python3.10 -m pip install '.[wave]'`，此方式只固定直接依赖，要求严格复现时请使用上述哈希清单。

### 生成发行包

从干净的源码目录运行。先在有网环境用 `cargo fetch --locked --manifest-path supervisor/Cargo.toml` 准备 Cargo 缓存。Python wheel 构建也需提前准备 `pyproject.toml` 中的构建依赖，或允许 pip 在隔离构建环境下载它们。

```sh
python3.10 -m pip wheel --no-deps -w dist .
export RUSTFLAGS="--remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo --remap-path-prefix=$PWD=/source"
cargo build --locked --offline --release --manifest-path supervisor/Cargo.toml
DFT_PYTHON=python3.10 ./packaging/release.sh
(cd dist && sha256sum -c ./*.tar.gz.sha256)
```

发布前在目标 Linux 系统核对二进制兼容性。CI 对 PR 和 main 执行测试并生成构建产物。仅推送与 `pyproject.toml` 版本匹配的 `v` 标签时，才会在验证成功后创建 GitHub Release。不会上传到 PyPI。下载后核对 SHA256SUMS，再解压 Linux 包，按包内 README 操作。

## 一次安装，在各个工程使用

使用 Codex 时，安装后运行 `dft setup codex --global`。随后进入任意工程目录启动 `codex`，在会话内用 `/mcp` 核对 `dft`。只接入单个工程时，在其根目录运行 `dft setup codex --project`。两者默认只开放随包知识。授权工程服务、配置预览和移除见[宿主指南](../harness/HOSTS.md)。

Linux 启动器 [dft](../dft) 只从自身所在位置选择程序，保留调用者的工作目录。在仓库根目录运行以下命令。

```sh
export PATH="$PWD:$PATH"
command -v dft
dft doctor
```

切换到自己的设计目录后，用 `dft` 打开交互终端。`./dft` 始终调用当前目录里的文件。如果当前工程也有旧版脚本，先用 `command -v dft` 核对入口。上面的 `PATH` 只对当前 shell 和子进程生效。

### 设计目录、程序目录和输出目录

- `dft -p dft.project.json` 按描述文件所在位置解释 JSON 中相对的 `root`。支持 `--root` 的命令优先采用显式指定的设计目录。
- `ssn` 和 `stack` 是自造模板，仅供演示和测试。使用 `./dft --example ssn` 或 `./dft --example stack` 查看。实际项目传入自己的工程描述。
- `dft flow build` 和 `dft connect` 的相对输出路径以当前目录为准。每次导出使用新目录。工程数据、TSDB、日志、站点审核材料和宿主配置应放在受控的项目区域。
- 入口优先使用 `DFT_PYTHON` 指定的解释器，其次是安装内可选的 `runtime/env/bin/python`，最后查找系统 `python3.9` 或 `python3`。需要 Python 3.9+。原生窗口另需 Tk 和显示环境。波形依赖见[读取器说明](../harness/integrations/wave-mcp/README.md)。

## 维护这份代码

| 位置 | 负责的工作 |
| --- | --- |
| [harness/dft_agent/](../harness/dft_agent/) | Python 应用，入口在 [cli/main.py](../harness/dft_agent/cli/main.py) |
| [supervisor/](../supervisor/) | Rust 作业监督器、现场约束、调度与恢复 |
| [harness/tests/](../harness/tests/) · [harness/tools/](../harness/tools/) | 分组回归、架构检查和开发工具 |
| [harness/eda/](../harness/eda/) · [harness/integrations/](../harness/integrations/) · [harness/skills/](../harness/skills/) | 原生 Tcl、波形后端、宿主技能 |
| [harness/profiles/](../harness/profiles/) · [harness/examples/](../harness/examples/) | 工程适配器的配置和示例材料 |
| [harness/build.py](../harness/build.py) · [harness/modules.txt](../harness/modules.txt) | 发布脚本和准许打包的 Python 源文件清单 |

从[按改动找代码](../ARCHITECTURE.md#按改动找代码)选择模块和回归组。以下命令从源码根目录执行。`make` 默认先找 `python3.9`，可通过 `PYTHON` 传入解释器的绝对路径。

```sh
make test-smoke
make build-cli OUT=build/dft.pyz
python3.9 -IB build/dft.pyz doctor
```

`make test-smoke` 包含 `make check` 和架构回归。`make build-cli` 生成一个独立的单文件应用，输出文件必须是新文件。上面的最后一行按本机的 Python 3.9 路径举例。源码和单文件程序未配套 Rust 监督器时，`doctor` 会报告 `pair_compatible: false`。

装有 Codex CLI 时可选跑 `make test-codex`。它使用临时 HOME、独立 Codex 配置和两个合成工程目录，调用 Codex app-server 核对 Skill 发现、离线卡片查询、工程字段过滤和移除后其他 MCP 服务的保留情况。测试不读取个人 Codex 凭据，不发起模型对话或启动 EDA。客户端升级时可用这条命令检查协议兼容性。

## 构建 Linux 配套安装

需要 Rust、C 工具链及锁定的离线 Cargo 依赖缓存。仅在准备好这些条件后运行。监督器使用 release 构建，debug 二进制仅用于测试。

```sh
make test-rust
make build-console
(
  cd console &&
  sha256sum -c SHA256SUMS &&
  ./dft doctor
)
```

`make build-console` 只创建新目录。已有 `console/` 时可以用 `make build-console CONSOLE=build/new-console` 构建另一个版本。根启动器默认选择仓库下的 `console/`。修改源码后，直接用 `python3.9 -EsB harness/agent.py doctor` 验证开发版本。独立发行目录也可整体部署，使用其中的 `./dft` 启动。

通用回归用 `make test`，默认在临时目录中构造输入。可选的 `make test-site DFT_TEST_SITE="$SITE"` 仅读取用户指定目录下的 `dft.project.json` 进行规划。可选依赖与跳过项见[验证层次](../ARCHITECTURE.md#验证层次)。

## 发布时核对许可

单文件 `dft.pyz` 内置项目的 [Apache 许可证 2.0](../LICENSE)。配套安装还会在根目录放置 `LICENSE` 和 [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt)，并保留 `fonts/NOTICE` 与 `fonts/LICENSE-APACHE`。这些外部文件都纳入 `SHA256SUMS`。`dft connect` 创建的技能目录和离线工作台导出的独立页面也附带项目许可。

更新 Rust 依赖、工具链或发布目标时，使用 `cargo metadata --locked --offline --filter-platform x86_64-unknown-linux-gnu --format-version 1 --manifest-path supervisor/Cargo.toml` 核对依赖，按实际目标替换平台名。同步检查依赖附带的授权文本、额外声明、内嵌库和链接的运行库。

## 安装、升级与回退

`console/`、`runtime/`、`build/` 和 `exports/` 均为本地目录。源码检出不会附带运行环境、商业 EDA 工具和现场作业。配对检查只核验应用与监督器的匹配关系。受控执行另有平台、许可和审批要求，详见[操作指南](../harness/QUICKSTART.md)。

建议并排安装不同版本，在新终端切换 `PATH`，核对配套文件，加载同版 Tcl 适配器并[重新登记](../harness/EDA.md)。`dft connect` 生成的配置绑定到安装绝对路径，迁移后应在新目录[重新生成](../harness/HOSTS.md)。旧会话可以继续使用原版。不要跨版本混用安装文件、令牌或站点复核记录。Flat 试跑需要独立审核 `source_root`，见[验证说明](../harness/VALIDATION.md)。

## 示例来源与复验

仓库只接受为 DFT Harness 从零编写的合成输入。请勿把真实工程或厂商案例改名后提交，也不要从中摘录报告、脚本、拓扑、设计名、测量值或文件摘要。问题复现可以只保留故障机理，用新的小电路和参数重建。

- 六个演示视图由 [workbench_examples.py](../harness/tools/workbench_examples.py) 生成。Flat、TAM、Chiplet 和混合装配由手写 JSON 定义。SSN 和堆叠示例分别使用双滤波核、三裸片链路，在临时目录内生成输入。覆盖率由虚构的故障数计算。
- 交付演练的报告摘要由 `sha("synthetic/report/" + id)` 得到。基线使用 `sha("synthetic/mux")`，观测由 [demo.py](../harness/dft_agent/owner/demo.py) 在本地生成。演练值不能用于现场签核。
- `integrations/wave-mcp/example/edges.vcd` 是手写的最小事件序列。另有 20 份 VCD 由随附小电路和测试平台仿真生成。复验命令见 [C27](../harness/integrations/wave-mcp/DEBUG.md)、[首错](../harness/integrations/wave-mcp/PATTERN.md) 和 [X 传播](../harness/integrations/wave-mcp/XTRACE.md)。在临时副本中重新仿真，比较时忽略 VCD 的 `$date` 段。

从源码根目录检查原始输入并重建六个视图，全程无需指定工程。

```sh
(
  set -e
  cd harness
  sha256sum -c examples.sha256
  tmp=$(mktemp -d)
  python3.9 -EsB -m tools.workbench_examples "$tmp/projects.json"
  cmp workbench/projects.json "$tmp/projects.json"
  rm "$tmp/projects.json"
  rmdir "$tmp"
)
```

构建时核对 `harness/examples.sha256` 及示例的来源标记。新增或修改合成数据时，请在提交中说明如何生成并复验，再更新清单中对应的条目。校验和可以发现内容变化，数据来源仍需人工审核。
