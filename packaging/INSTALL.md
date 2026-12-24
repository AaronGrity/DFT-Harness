# DFT Harness for Linux x86_64

Verify the downloaded archive against the published SHA-256 before extraction. From the extracted directory, run these commands with Python 3.9 or newer.

```sh
./install.sh --offline
export PATH="$HOME/.local/bin:$PATH"
dft doctor
dft setup codex --global
cd /path/to/your/design
codex
```

The final three commands are for Codex users. Check `/mcp` for `dft` in a new session. The default server offers `dft_capabilities` and `dft_lookup` for offline guidance. To install only in the current design root, use `dft setup codex --project` there. Add `--dry-run` to preview or `--remove` to uninstall the selected scope.

使用 Codex 时，可一次接入后直接在工程目录提问。`dft host` 查看配置，`/mcp` 确认会话。默认查询随包知识。需要查询已授权的工程证据时，在工程根目录运行 `dft setup codex --project -p ./dft.project.json --disclosure "$DISCLOSURE"`。详见 [宿主指南](https://github.com/AaronGrity/DFT-Harness/blob/main/harness/HOSTS.md)。

In an approved RTL project, `dft setup codex --project --flow` enables project discovery and script previews. Add `--flow-out .dft-review` for a new draft and `--flow-job .dft-job` for a private input copy. Keep all needed options when reconfiguring. The separate single-plan service requires a frozen plan and operator approval to run Tessent.

工程根目录可先用 `dft flow discover` 做本地盘点。启用 `--flow` 前请确认宿主可接收相对路径、设计元数据和生成命令。先在新会话中查看 `dft_flow_discover` 和 `dft_flow_plan`，执行另需站点授权。

To check evidence before Codex answers, add `--auto-check` to the project Flow setup. Review the command in [Codex hooks](https://developers.openai.com/codex/hooks/) with `/hooks` before trusting it. The check runs locally for matching prompts in the registered root. It never runs Tessent or grants signoff.

在获准的工程根目录运行 `dft setup codex --project --flow --auto-check`，在新会话中用 `/hooks` 审阅，用 `/mcp` 核对服务。重配时保留全部需要的参数。要核对端口语义，需另加 `--flow-spec "$DFT_SPEC" --flow-review "$DFT_REVIEW" --flow-review-sha256 "$DFT_REVIEW_SHA"`，使用站点核准的设计声明、审核记录和独立确认的摘要。未绑定时仅提示待核事项。单次检查及 Claude Code、Pi 配置导出见 `dft flow assist --help`。

Use `--prefix /path/to/new/location` to install another version alongside an existing one. The launcher is under `bin`. Keep the selected Python interpreter installed. The supervisor is precompiled. Running approved EDA jobs also requires the site's worker at `/usr/bin/python3.9`, tools, licenses and authorization.

For raw waveforms, use CPython 3.10 or newer and `./install.sh --wave` instead of the first command above. On a matching connected system, prepare a matching offline wheel directory with `python3.10 -m pip download --only-binary=:all: --require-hashes -r console/requirements-py310.txt -d wheels` for Python 3.10, or use `console/requirements.txt` with Python 3.11+. Copy the directory to the target and install with the corresponding `DFT_PYTHON` value. Wave MCP needs GTKWave's `vcd2fst` for VCD input. GUI use requires Tk and an X display.

在解压目录下执行上述命令即可安装，默认无需联网、管理员权限或 Rust。可以直接使用 `./dft doctor` 检查解压版。离线波形安装需要用相同平台的 Python 3.10 或 3.11 提前下载依赖。已有安装会保留，请用新的 `--prefix` 目录安装另一版。执行实际 EDA 作业还需站点工具、授权、许可和固定的 Python 3.9 工作进程。

[Full installation guide / 完整安装指南](https://github.com/AaronGrity/DFT-Harness/blob/main/docs/development.md)
