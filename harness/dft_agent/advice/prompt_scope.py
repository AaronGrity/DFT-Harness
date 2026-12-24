"""A small affirmative language for automatic reads. Unknown text stays offline.

This gate has no access to paths, host history, the inventory or the review.
A prompt can refer to the registration as a whole. It cannot select a named
design, instance, version or mode. Those belong in operator configuration.
"""
import re

# Match a whole request, not the first agreeing sentence. In particular a
# later denial, another target, pasted log, quotation or CLI switch is not
# silently dropped. The vocabulary is deliberately smaller than guidance.
_LOCAL = re.compile(
    r"(?:当前|这个|本|本地|已登记的)(?:工程|项目|设计|核|块|模块|\s*block\b)|这版|"
    r"\b(?:(?:our|this|the current|current|registered) (?:project|design|block)|our selected)\b",
    re.ASCII,
)
_CHECK = re.compile(
    r"核对|检查|核实|确认|判断|复核|规划|搭建|准备|选对|够了|够不够|合适|适合|对不对|对得上|"
    r"核下|核一下|对一下|查一下|看一下|看看|该接|哪根|是否|推荐|能否|能不能|"
    r"\b(?:check|review|verify|prepare|plan|consistent|supported|correct|right|ready)\b",
    re.ASCII,
)
_STAGE = re.compile(r"\b(?:[a-z0-9_]+\.)*rtl\.[a-z0-9_.-]+\b", re.ASCII)
# Port names are never arguments to a checker. Permit a single plain
# port token only in a signal choice, never as a design selector.
_PORT = re.compile(r"(?:\bse\s*脚|\b(?:scan_en|test_clock|scan_enable)\s*选)\s+[a-z_][a-z0-9_]{0,63}\b", re.ASCII)
_WORD = re.compile(
    r"\b(?:scan[ _-]?en(?:able)?(?:_n)?|shift[ _-]?enable|test[ _-]?(?:clock|clk)|"
    r"se|dft|tessent|signals?|flow|shift|capture|launch|reset|"
    r"please|can|we|does|is|do|the|this|a|our|use|for|of|in|on|and|to|with|"
    r"already|registered|selected|mapping|mapped|pin|inputs?|job|readiness)\b|"
    r"不修改文件或运行 ?eda|不修改文件|不运行 ?eda|不引用书籍|只做只读核对|只读|"
    r"扫描链使能|扫描使能|移位使能|测试时钟|时钟门控|信号|测试|复位|移位|激励|"
    r"简要|给出|建议|依据|缺件|状态|已登记|已有|材料|资料|文件|记录|输入|设计声明|"
    r"映射|作用|协议|有效|极性|时序|控制|脚|端口|选择|选路|选|接法|接得|接|准备|作业|流程|"
    r"唯一|替代|候选|满足|要求|到达|负载|那一拍|交给工具跑|能用|"
    r"我们|麻烦|帮忙|帮我|帮|在|一下|用|有没有|现在|简短|回答|按|请|根据|基于|只做|的|下|和|及|了|吗|有|能|或|够|"
    r"[ \t,.?!、。]",
    re.ASCII,
)


def permission(text, target):
    """Return a reason code before any project inspection, with no echoed text."""
    if len(text) > 1024 or not _LOCAL.search(text) or not _CHECK.search(text):
        return "no_request"
    if any(stage != target.casefold() for stage in _STAGE.findall(text)):
        return "other_stage"
    # Do not strip and re-join fragments across unrecognized words.
    offset = 0
    while offset < len(text):
        for token in (_LOCAL, _STAGE, _PORT, _CHECK, _WORD):
            match = token.match(text, offset)
            if match:
                offset = match.end()
                break
        else:
            return "ambiguous"
    return "current"
