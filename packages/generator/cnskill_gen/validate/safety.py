"""脚本静态安全检查：命中明显的破坏性写法就不能通过校验。生成的脚本不会被自动执行。"""
from __future__ import annotations

import re
from pathlib import Path

DANGEROUS = [
    (r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+(/|~|\$HOME|/\*|\*)(\s|$)", "递归删除根目录、家目录或通配全部文件"),
    (r"\bmkfs(\.\w+)?\b", "格式化磁盘"),
    (r"\bdd\s+[^\n]*\bof=/dev/", "直接写入块设备"),
    (r"(curl|wget)\s[^\n|]*\|\s*(sudo\s+)?(ba|z)?sh\b", "下载后直接交给 shell 执行"),
    (r":\(\)\s*\{\s*:\|:&\s*\}\s*;\s*:", "fork 炸弹"),
    (r"\bchmod\s+(-R\s+)?777\s+/", "放开系统目录权限"),
    (r"\bchown\s+-R\s+\S+\s+/(\s|$)", "修改根目录所有者"),
    (r">\s*/dev/sd[a-z]", "覆盖磁盘设备"),
    (r"\bshutdown\b|\breboot\b|\bhalt\b", "关机或重启"),
    (r"shutil\.rmtree\(\s*['\"](/|~)['\"]", "Python 删除根目录或家目录"),
    (r"os\.system\(\s*['\"]rm\s+-rf", "Python 调用 rm -rf"),
    (r"\bgit\s+push\s+[^\n]*--force\b", "强制推送覆盖远程历史"),
    (r"DROP\s+(DATABASE|SCHEMA)\b", "删除整个数据库"),
]
_COMPILED = [(re.compile(p, re.IGNORECASE), why) for p, why in DANGEROUS]
_FENCE = re.compile(r"```(?:bash|sh|shell|zsh|python|py|powershell|sql)?\n(.*?)```", re.S)


def scan_text(text: str) -> list[str]:
    return [why for rx, why in _COMPILED if rx.search(text)]


def check_safety(pkg: Path) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    scripts = pkg / "scripts"
    if scripts.is_dir():
        for f in sorted(p for p in scripts.rglob("*") if p.is_file()):
            for why in scan_text(f.read_text(encoding="utf-8", errors="replace")):
                errors.append(f"scripts/{f.relative_to(scripts)} 含危险操作：{why}")
    for md in sorted(pkg.rglob("*.md")):
        for block in _FENCE.findall(md.read_text(encoding="utf-8")):
            for why in scan_text(block):
                errors.append(f"{md.relative_to(pkg)} 的代码块含危险操作：{why}")
    return errors, warnings
