"""Safe input diagnostics shared by local clients."""

from dft_agent.core.errors import InputError, error_message


def problem(err):
    if isinstance(err, FileExistsError):
        return "目标已存在，请选择新文件"
    if isinstance(err, FileNotFoundError):
        return "文件或目录不存在，请检查输入路径"
    if isinstance(err, PermissionError):
        return "没有访问权限"
    if isinstance(err, InputError):
        return error_message(err)
    return "无法读取该输入或定位所选项目。请检查 ID 和文件格式，参见 ./dft ui --help"
