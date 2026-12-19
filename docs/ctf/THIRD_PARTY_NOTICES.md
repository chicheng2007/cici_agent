# 第三方声明（Third-Party Notices）

本项目 `ctf/skills/` 下以下技能由外部项目转换收录，遵循其原始许可证：

- 来源仓库：<https://github.com/ljagiello/ctf-skills>
- 作者：Lukasz Jagiello（© ljagiello）
- 许可证：MIT License（全文见下）
- 抓取日期：2026-12-19

## 收录清单

| 本项目文件 | 上游来源 | 说明 |
| --- | --- | --- |
| `ctf/skills/ctf-web.md` | `ctf-web/SKILL.md` | 去除上游 YAML frontmatter，按本项目格式重写 `when` / `tags`，正文未改动，尾部附来源声明 |
| `ctf/skills/ctf-forensics.md` | `ctf-forensics/SKILL.md` | 同上 |
| `ctf/skills/ctf-pwn.md` | `ctf-pwn/SKILL.md` | 同上 |

上述正文中提到的同目录相对链接（如 `auth-jwt.md`、`linux-forensics.md` 等）对应的上游附属文件**未**收录在本仓库中；完整参考文档见上游仓库相应类目目录。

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
