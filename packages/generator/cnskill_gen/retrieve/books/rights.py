"""能不能用，由代码按来源和年代判断。许可说不清就按不能用处理。"""
from __future__ import annotations

import re
from datetime import date

from .models import Rights

_OPEN = re.compile(r"^(cc0|public domain|(cc[ -]?by|attribution)([ -](nc|sa|noncommercial|sharealike))*)\b(?!.*(noderiv|\bnd\b))", re.I)


def by_year(year: int | None) -> Rights:
    """美国出版满 95 年进入公有领域。"""
    limit = date.today().year - 96
    if year and 1400 < year <= limit:
        return Rights(ok=True, basis="public_domain", evidence=f"{year} 年出版，早于 {limit + 1} 年")
    return Rights(ok=False, basis="unknown", evidence=f"{year} 年出版，仍可能在版权期内" if year else "查不到出版年份")


def by_license(name: str, source: str) -> Rights:
    """只用于有人工审核的书库。任何人都能上传的网站，许可是上传者自己填的，不能信。"""
    if _OPEN.match(name.strip()):
        return Rights(ok=True, basis="open_license", evidence=f"{source}标明许可：{name}")
    return Rights(ok=False, basis="unknown", evidence=f"许可不允许改编或不明确：{name or '未注明'}")
