"""生成 cnskill.org 静态官网。用法：python3 scripts/build_site.py [输出目录，默认 _site]"""
from __future__ import annotations

import html
import json
import os
import shutil
import sys
import zipfile
from collections import Counter
from pathlib import Path

from catalog import CatalogError, ROOT, SKILLS_DIR, load_all

DOMAIN = "cnskill.org"
REPO = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("CNSKILL_REPO", "Clycheng/cnskill")
REPO_URL = f"https://github.com/{REPO}"
SITE_URL = f"https://{DOMAIN}"


def e(value) -> str:
    return html.escape(str(value), quote=True)


def install_commands(slug: str) -> str:
    return (
        f"curl -L -o {slug}.zip {SITE_URL}/dl/{slug}.zip\n"
        f"unzip -o {slug}.zip -d ~/.claude/skills/"
    )


def page(title: str, description: str, body: str, path: str, depth: int) -> str:
    base = "../" * depth
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<link rel="canonical" href="{SITE_URL}/{path}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:url" content="{SITE_URL}/{path}">
<link rel="icon" href="{base}favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{base}style.css">
</head>
<body>
<a class="skip" href="#main">跳到正文</a>
<header class="bar">
  <a class="brand" href="{base}index.html" aria-label="cnskill 首页"><span class="brand-cell">技</span>cnskill</a>
  <nav aria-label="主导航">
    <a href="{base}index.html#skills">技能</a>
    <a href="{base}index.html#install">安装</a>
    <a href="{REPO_URL}/blob/main/CONTRIBUTING.md">投稿</a>
    <a href="{REPO_URL}">GitHub</a>
  </nav>
</header>
<main id="main">
{body}
</main>
<footer class="foot">
  <p>cnskill.org 收录给 AI 助手用的中文 skill。每个 skill 的来源和许可写在它自己的页面上。</p>
  <p><a href="{REPO_URL}">源代码与全部 skill</a> · <a href="{REPO_URL}/issues">提建议或报错</a></p>
</footer>
<script src="{base}copy.js" defer></script>
</body>
</html>
"""


def code_block(text: str, label: str) -> str:
    return (
        f'<div class="code"><pre><code>{e(text)}</code></pre>'
        f'<button type="button" class="copy" data-copy="{e(text)}" aria-label="复制{e(label)}">复制</button></div>'
    )


def index_page(skills: list[dict]) -> str:
    hero_chars = "".join(f'<span class="cell" aria-hidden="true">{c}</span>' for c in "中文技能库")
    cats = Counter(s["category"] for s in skills)
    rows = []
    for s in sorted(skills, key=lambda s: (s["category"], s["slug"])):
        rows.append(f"""<li class="row">
  <a class="row-link" href="skills/{e(s['slug'])}/">
    <span class="row-title">{e(s['title'])}</span>
    <span class="row-slug">{e(s['slug'])}</span>
  </a>
  <p class="row-summary">{e(s['summary'])}</p>
  <p class="row-meta">{e(s['category'])}，{len([f for f in s['files'] if f.endswith('.md')])} 个文件，{e(s['license'])}</p>
</li>""")
    cat_text = "、".join(f"{e(c)} {n} 个" for c, n in cats.most_common())
    first = skills[0]["slug"] if skills else "skill-name"
    body = f"""
<section class="hero">
  <h1 class="tianzige"><span class="sr-only">中文技能库</span>{hero_chars}</h1>
  <p class="lede">给 Claude Code 这类 AI 助手用的中文 skill。每个都写明能做什么、来源是什么，下载后放进 skills 目录就能用。</p>
</section>

<section id="skills" class="block">
  <h2>全部技能</h2>
  <p class="note">现在收录 {len(skills)} 个：{cat_text}。</p>
  <ul class="rows">
{''.join(rows)}
  </ul>
</section>

<section id="install" class="block">
  <h2>怎么安装</h2>
  <ol class="steps">
    <li><p>在技能页面复制安装命令，在终端里运行。以“{e(first)}”为例：</p>{code_block(install_commands(first), '安装命令')}</li>
    <li><p>想只在某个项目里用，把最后的 <code>~/.claude/skills/</code> 换成项目里的 <code>.claude/skills/</code>。</p></li>
    <li><p>重新打开 Claude Code，直接提问。问题对得上时，它会自己调用这个 skill。</p></li>
  </ol>
</section>

<section class="block">
  <h2>投稿</h2>
  <p>欢迎提交你写的中文 skill。要求只有三条：用中文写、说明来源、写清许可。具体格式见<a href="{REPO_URL}/blob/main/CONTRIBUTING.md">收录规范</a>，按规范提一个 Pull Request 就行。</p>
</section>
"""
    return page("cnskill · 中文技能库", "给 Claude Code 等 AI 助手用的中文 skill，开源，下载即用。", body, "", 0)


def skill_page(s: dict) -> str:
    examples = "".join(f"<li>{e(x)}</li>" for x in s["examples"])
    files = "".join(f"<li><code>{e(f)}</code></li>" for f in s["files"])
    src = f"{REPO_URL}/tree/main/skills/{s['slug']}"
    body = f"""
<article class="detail">
  <p class="crumb"><a href="../../index.html#skills">全部技能</a> / {e(s['category'])}</p>
  <h1>{e(s['title'])}</h1>
  <p class="lede">{e(s['summary'])}</p>

  <h2>安装</h2>
  {code_block(install_commands(s['slug']), '安装命令')}
  <p class="note">也可以<a href="../../dl/{e(s['slug'])}.zip">直接下载压缩包</a>，或在 <a href="{src}">GitHub</a> 上查看全部文件。</p>

  <h2>可以这样问</h2>
  <ul class="asks">{examples}</ul>

  <h2>什么时候会被调用</h2>
  <div class="desc">{e(s['description'])}</div>

  <dl class="facts">
    <dt>来源</dt><dd>{e(s['source'])}</dd>
    <dt>许可</dt><dd>{e(s['license'])}</dd>
    <dt>收录日期</dt><dd>{e(s['added'])}</dd>
    <dt>skill 名称</dt><dd><code>{e(s['name'])}</code></dd>
  </dl>

  <details class="files">
    <summary>包含的文件（{len(s['files'])} 个）</summary>
    <ul>{files}</ul>
  </details>
</article>
"""
    return page(f"{s['title']} · cnskill", s["summary"], body, f"skills/{s['slug']}/", 2)


def zip_skill(slug: str, out: Path) -> None:
    src = SKILLS_DIR / slug
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file() and p.name != "cnskill.yaml":
                z.write(p, f"{slug}/{p.relative_to(src).as_posix()}")


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_site"
    try:
        skills = load_all()
    except CatalogError as err:
        print("检查未通过：\n" + str(err))
        sys.exit(1)
    if out.exists():
        shutil.rmtree(out)
    (out / "dl").mkdir(parents=True)
    for asset in (ROOT / "site").iterdir():
        shutil.copy(asset, out / asset.name)
    (out / "CNAME").write_text(DOMAIN + "\n", encoding="utf-8")
    (out / "index.html").write_text(index_page(skills), encoding="utf-8")
    for s in skills:
        d = out / "skills" / s["slug"]
        d.mkdir(parents=True)
        (d / "index.html").write_text(skill_page(s), encoding="utf-8")
        zip_skill(s["slug"], out / "dl" / f"{s['slug']}.zip")
    catalog = [{k: s[k] for k in ("slug", "title", "category", "summary", "license", "added")} for s in skills]
    (out / "skills.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {out}：{len(skills)} 个 skill")


if __name__ == "__main__":
    main()
