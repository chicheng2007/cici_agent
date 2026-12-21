---
name: ctf-web
when: Web 题：拿到 URL 或源码、表单，检查 SQLi / XSS / SSRF / LFI / JWT / 上传 / 反序列化
tags: web, sql, ssrf
---
用于 Web 题的入口梳理与常见漏洞验证（先看源码/抓包，再按信任边界逐个试）。
1. 看源码目录与入口：路由、模板、中间件、鉴权、数据库/文件/命令调用点；黑盒先抓包并枚举参数、Cookie、Header。
2. 划信任边界：列出每个输入进入 SQL、文件路径、URL 请求、模板、反序列化的位置与预期权限。
3. SQLi：单引号/布尔/时间盲注试探；源码题看字符串拼接与 ORM 原生查询；用 sqlite3/mysql 客户端手工复核。
4. XSS：看输出转义与模板 autoescape；先弹 `alert(1)`，再看能否读 Cookie 或调用内部接口。
5. SSRF：找 URL 参数与 requests/urllib 调用；试 `127.0.0.1`、`localhost`、内网段、云元数据、`file://`，注意重定向与黑名单绕过。
6. LFI / 路径穿越：看 open/include/模板加载/下载接口；试 `../`、绝对路径、编码绕过与 `php://filter`。
7. JWT / 会话：检查算法与密钥来源；试 `alg:none`、弱密钥爆破、`kid` 注入、过期校验缺失与 Cookie 伪造。
8. 上传：看扩展名、MIME、内容检测与解析目录；尝试绕过后确认能否访问或执行上传文件。
9. 反序列化：看 pickle / yaml.load / php unserialize 等入口的输入是否可控；先构造无副作用探针再升级到 RCE。
10. 收尾：把 PoC 收敛成一条可复现命令或脚本，记录请求与响应。
验证：用 PoC 从本地/远端读出 flag（或服务端返回的 flag 证据），确认不是客户端占位值。
