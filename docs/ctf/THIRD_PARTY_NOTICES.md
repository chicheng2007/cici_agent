# 第三方声明（Third-Party Notices）

本项目 `ctf/skills/` 下以下技能由外部项目转换收录，遵循其原始许可证：

- 来源仓库：<https://github.com/ljagiello/ctf-skills>
- 作者：Lukasz Jagiello（© ljagiello）
- 许可证：MIT License（全文见下）
- 抓取日期：2026-12-19

## 收录清单

| 本项目文件 | 上游来源 | 说明 |
| --- | --- | --- |
| `ctf/skills/ctf-web.md` | `ctf-web/SKILL.md` | 基于上游 SKILL.md 改写精简（自包含中文版） |
| `ctf/skills/ctf-forensics.md` | `ctf-forensics/SKILL.md` | 基于上游 SKILL.md 改写精简（自包含中文版） |
| `ctf/skills/ctf-pwn.md` | `ctf-pwn/SKILL.md` | 基于上游 SKILL.md 改写精简（自包含中文版） |

上述技能已改写为自包含中文精简版，正文不再保留上游同目录相对链接；完整参考文档见上游仓库相应类目目录。

转换脚本：`tests/ctf/scripts/import_skills.py`。

## MIT License

```text
MIT License

Copyright (c) 2026 Lukasz Jagiello

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```


## pwnkit —— 经作者授权收录

- 来源仓库：<https://github.com/Cyy0722/ctf>（`pwnkit` 分支）
- 上游路径：`pwnkit/evidence/`（`elfread.py`、`probe.py` 等）
- 作者：Cyy0722
- 本仓库位置：`ctf/cici/tools/pwnkit_ev/`（v0.12.0 起 vendored，`elf_evidence` 工具基于它）
- 许可：上游仓库暂未放 LICENSE 文件；**经作者授权**收录，按本仓库 MIT License 分发
- 本仓库改动：修过 `is_binary` UTF-8 边界误判、evidence target 路径泄漏（见 CHANGELOG 0.12.0）
