# cnskill · 中文技能库

给 Claude Code 这类 AI 助手用的中文 skill。官网：<https://cnskill.org>

## 现在有什么

| skill | 做什么 | 许可 |
|---|---|---|
| [obviously-awesome](skills/obviously-awesome/) | 按 April Dunford 的五步法给产品做定位 | CC BY-NC 4.0 |

完整列表和安装命令见官网。

## 安装一个 skill

```bash
curl -L -o obviously-awesome.zip https://cnskill.org/dl/obviously-awesome.zip
unzip -o obviously-awesome.zip -d ~/.claude/skills/
```

只想在某个项目里用，把 `~/.claude/skills/` 换成项目里的 `.claude/skills/`。

## 投稿

见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 仓库结构

```
skills/<名称>/SKILL.md      skill 本体（AI 助手读取）
skills/<名称>/cnskill.yaml  收录信息（官网读取，安装包里不带）
scripts/check.py            检查所有 skill 是否符合收录规范
scripts/build_site.py       生成官网到 _site/
site/                       官网样式和脚本
```

本地预览官网：

```bash
python3 -m pip install pyyaml
python3 scripts/build_site.py && python3 -m http.server -d _site 8000
```

## 许可

仓库里的脚本和网站代码用 MIT 许可（见 [LICENSE](LICENSE)）。每个 skill 的许可写在它自己的 `cnskill.yaml` 里，以那里为准。
