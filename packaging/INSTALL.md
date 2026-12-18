# DFT Harness for Linux x86_64

Verify the downloaded archive against the published SHA-256 before extraction. From the extracted directory, run these commands with Python 3.9 or newer.

```sh
./install.sh --offline
export PATH="$HOME/.local/bin:$PATH"
dft doctor
dft --plain --example flat --view wave --select drc-overlap
```

Use `--prefix /path/to/new/location` to install another version alongside an existing one. The launcher is under `bin`. Keep the selected Python interpreter installed. The supervisor is precompiled. Running approved EDA jobs also requires the site's worker at `/usr/bin/python3.9`, tools, licenses and authorization.

For raw waveforms, use CPython 3.10 or newer and `./install.sh --wave` instead of the first command above. On a matching connected system, prepare a matching offline wheel directory with `python3.10 -m pip download --only-binary=:all: --require-hashes -r console/requirements-py310.txt -d wheels` for Python 3.10, or use `console/requirements.txt` with Python 3.11+. Copy the directory to the target and install with the corresponding `DFT_PYTHON` value. Wave MCP needs GTKWave's `vcd2fst` for VCD input. GUI use requires Tk and an X display.

在解压目录下执行上述命令即可安装，默认无需联网、管理员权限或 Rust。可以直接使用 `./dft doctor` 检查解压版。离线波形安装需要用相同平台的 Python 3.10 或 3.11 提前下载依赖。已有安装会保留，请用新的 `--prefix` 目录安装另一版。执行实际 EDA 作业还需站点工具、授权、许可和固定的 Python 3.9 工作进程。

[Full installation guide / 完整安装指南](https://github.com/AaronGrity/DFT-Harness/blob/main/docs/development.md)
