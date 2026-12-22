# 收录规范

欢迎提交中文 skill。一个 skill 是 `skills/` 下的一个目录，提一个 Pull Request 即可。

## 三条硬要求

1. **用中文写**。触发描述和正文以中文为主，专有名词可以保留英文。
2. **说明来源**。自己的经验、公开资料、书籍蒸馏都可以，但要写清楚。基于书籍或他人作品的，必须说明不是原作、也不是官方作品，引用原文要短。
3. **写清许可**。你得有权以这个许可发布这些内容。

## 目录格式

```
skills/<名称>/
├── SKILL.md         必需。frontmatter 里的 name 必须等于目录名
├── cnskill.yaml     必需。收录信息
└── references/…     可选。SKILL.md 里用相对路径引用
```

目录名只能用小写字母、数字和连字符，比如 `meeting-notes`。

`SKILL.md` 开头：

```yaml
---
name: meeting-notes
description: |
  什么时候该调用这个 skill，什么时候不该。写具体的场景和用户会说的话。
---
```

`cnskill.yaml`：

```yaml
title: 会议纪要整理          # 官网上显示的中文名
category: 办公效率           # 分类，尽量用已有的
summary: 一句话说明它做什么。
examples:                    # 2–4 个用户会怎么问
  - 帮我把这段会议录音整理成纪要
source: 作者自己的工作流程总结。
license: MIT
maintainer: 你的 GitHub 用户名
added: 2026-12-21
```

## 提交前

```bash
python3 -m pip install pyyaml
python3 scripts/check.py
```

检查通过后再提 PR。CI 会再跑一遍，合并后官网自动更新。

## 不收录

- 只是一段提示词、没有明确使用场景的内容
- 冒充真人或机构、或者照搬整本书或付费内容的内容
- 会让 AI 助手做危险操作却不加确认的流程
