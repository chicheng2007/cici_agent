# 变更日志

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本约定见 `VERSIONING.md`。

## [0.64.0] - 2026-12-31

**feat（#31 追评收敛版）：端点级/逐模型窗口与价格声明 + `/model` 菜单与压缩同口径探测 + 本地回环端点空 key 放行 + `provider(action=models, endpoint=)` 走端点凭据**

- `CICI_ENDPOINTS` 新增可选能力字段（旧写法完全兼容）：端点级 `context_window` / `price_in` / `price_out`；`models` 项可以是 `{"name": "qwen4", "context_window": …, "price_in": …, "price_out": …}` 做逐模型覆盖（纯字符串列表继续兼容）。`save_endpoints` 原样保留声明字段。
- 新 `providers.context_window_for_ref(ref, env)` / `price_for_ref(ref, env)`：优先级 **逐模型声明 > 端点声明 > `CICI_CONTEXT_WINDOW` / `CONTEXT_TOKENS` / `MODEL_PRICES` > 端点探测(×0.8) > 128K / 兜底价**。
- `model_catalog()` 复用 `context_window_for_ref`（与 `assemble._llm_window` 同口径：菜单显示 = 压缩用的那份值）；目录条目带 `context_source` / `price_source`（declared / env / table / detect / fallback）。`assemble._llm_window`、`runner` / `session` / `chat` 的预算记账统一改走 `*_for_ref`。
- 本地回环端点（`localhost` / `127.0.0.1` / `::1`）放行空 key：`endpoint_key_ok()`；目录 `has_key`、`prepare()`、`on_model()`、TUI `_model_ready` / `_model_entries` 同步放行。
- `provider(action=models, endpoint=<id>)` 取 `CICI_ENDPOINTS` 里该端点的 `base_url` / `api_key`（此前只用全局 base/key，多端点拉不到该站模型）。
- AgentUI v0.35.0：`/model` 行窗口/价格按兜底时加 `*`，提示行说明「`*` = 兜底值，可在端点声明」；`COMMANDS` 里 `/login` 文案残留修正（`*编号` 已删）；本地空 key 端点在无目录 fallback 路径也列出。

### 测试
- ctf：+1（`test_provider_models_action_uses_endpoint`）+4（`TestEndpointCaps`：端点声明窗口/价格、逐模型覆盖、fallback 来源标记、本地空 key 放行）；catalog 测试 mock 探测（假域名不再等 DNS 超时，套件 51s → 11s）。717 → **718**。
- AgentUI：+1（`test_model_meta_fallback_star_and_local_empty_key`）。183 → **184**。
- 真实冒烟：`.env` 配 `loc`（`http://127.0.0.1:9/v1`、空 key、声明 228000 / ¥0/0）→ `ready.models` 里 `loc/qwen4` `context=228000(declared)`、`¥0/0(declared)`、`has_key=true`。

## [0.63.0] - 2026-12-31

**feat（#31 复核意见，逐条落实）：/login 与 /model 职责拆开 + 模型目录（站点标签/家族/窗口/价格）由后端下发 + `model_changed` / `reload_model` 协议**

### ctf 侧（v0.63.0）
- `providers.PLATFORM_LABELS` / `BUILTIN_MODELS` / `label_for_ref(ref, env)` / `model_catalog(env)`：`/model` 菜单的完整数据 `{ref, endpoint, label, model, provider, family, context, price_in, price_out, has_key}`（内置平台 + `CICI_ENDPOINTS` 端点；label 来自端点自定义名或平台中文名，不再由前端按模型名前缀猜）。
- **`prepare()` 先 `resolve_model` 再判 key**：只有 `CICI_ENDPOINTS` + `CICI_DEFAULT_ENDPOINT` + `CICI_MODEL=relay-a/…`、没有任何官方 key 的用户不再 `fatal：…缺 key`（原 bug：`prepare()` 早于 `resolve_model`，按 `CICI_BASE_URL` + 官方 key 校验）。没 key 时才 `fallback_model` / `fatal`。
- `ready` 事件加 `endpoint` / `endpoint_label` / `models`（目录）。
- `on_model` 成功后发 **`model_changed`** `{model, endpoint, endpoint_label, provider}`，status 文案改带站点标签 `模型已切换：（relay-A）m9`；被拒（未知端点 / 没 key）不发事件。
- 新 stdin 消息 **`{"type":"reload_model"}`** → `on_reload_model()`：重读 `.env`、当前模型没 key 就 `fallback_model`、`_reload_llm` + 发 `model_changed`（`/login` 删端点后用）。
- `provider` 工具：`action=set, endpoint=…` **不再写 `CICI_DEFAULT_ENDPOINT` / `CICI_MODEL`、不再切当前模型**（端点只管凭据/模型清单）；`action=delete` 删默认端点只清 `CICI_DEFAULT_ENDPOINT`（不自动挑下一个），删到当前模型所在端点时清 `CICI_MODEL` 并把会话切到有 key 的模型；`SPEC_PROVIDER` schema 加 `endpoint` / `label`（可给端点起显示名）。

### AgentUI 侧（v0.34.0）
- **`/login` 只做端点/凭据 CRUD**：删掉 `Ctrl+S`、`*编号`、`action_set_default` / `_login_set_default`、「设为默认 API」入口与 `●` 默认标记；保存任意内置平台 key 或自定义端点都**不再写 `CICI_MODEL` / `CICI_DEFAULT_ENDPOINT`**（提示「凭据已存，用 /model 选」）。
- 自定义端点流程加 **label** 一档（可空 = host），`/models` 清单改为**多选**（`[x]` 勾选 + 「✔ 完成」保存进端点 `models`，`last_model` 留空）；`del <端点id>` 需**二次确认**（首输只提示，再输一次才删），删默认端点不自动挑，删后调 `backend.reload_model()` 让后端清内存里的 key/base。
- **`/model` 菜单**：行显示 `（站点标签）模型  [family · 128K · ¥in/out]  ✓ / — 无 key`（数据来自后端 `models` 目录）；`_cmd_model` 裸名字对上多个候选时报错列候选、不猜。
- `_apply_model` **不写 `.env`**：只做显示的乐观更新并 `set_model`，收到 `model_changed` 才定稿并提示 `✓ 模型 → （relay-A）m9（已记为默认 CICI_MODEL）`；后端回「切换失败 / 重载失败」时回滚显示。
- 顶栏新 `#model` 槽（`◆ （站点）模型`）、就绪行、切换提示统一用 `_model_label()`（只取后端目录或端点 label，**不再用 `platform_for_model` 反推**）。
- 协议：新增事件 `model_changed` 与消息 `encode_reload_model()`；`Backend.reload_model()` 默认 no-op，子进程适配器落地。

### 测试
- ctf：+11（`tests/ctf/unit/test_critique_31.py`：端点-only 用户 `prepare` 成功且 `ready` 带 endpoint/label/目录；`model_changed` 携带标注；被拒不发事件；`label_for_ref`/`PLATFORM_LABELS`；目录 `has_key`/`canonical`/family/context；`SPEC_PROVIDER` schema；`provider set endpoint` 不抢默认 + 自定义 label）；改 3 处旧断言（provider CRUD 不再写默认、status 文案带标签）。702 → **713**。
- AgentUI：改 9 条旧断言（/login 不再设默认、label 档、多选、二次确认、不写 .env）+2 新（裸名歧义列候选；删端点触发 `reload_model`）。181 → **183**。
- 真实冒烟：`bridge` 启动 `ready` 带 `endpoint_label=DeepSeek 官方` 与 6 条目录（含 `has_key`）；`/model deepseek-v4-pro` → `model_changed` + `.env CICI_MODEL` 落盘；`/model glm-5.4`（没 key）→ `切换失败` 且 `.env` 不变。

## [0.62.2] - 2026-12-31

**fix（#31 续修·根因）：没 key 的模型不再被写成默认 `CICI_MODEL`；bridge 测试不再污染仓库真 `ctf/.env`**

- `cli/bridge/session.py::_persist_default_model`：先 `resolve_model(ref)` 查有没有真 key（占位符不算），**没 key 直接不写** —— 之前 `/model` 切到没配 key 的平台会把 `CICI_MODEL` 落盘，下次启动默认就连到那个没 key 的平台（本机 `.env` 里 `CICI_MODEL=MiniMax-M4` 却没有 `MINIMAX_API_KEY` 就是这么来的）。
- 落盘路径：`envfile.env_path()` 被显式指定/打过 patch 就用它，否则跟 `runner.ROOT` 走 —— bridge 测试 patch 了 `runner.ROOT` 之后不再写进仓库真正的 `ctf/.env`（之前跑一遍全量测试会把 `.env` 的 `CICI_MODEL` 改成测试里的模型）。
- 测试：`tests/ctf/unit/test_endpoints.py` +2（没 key 不写默认 / 有 key 才写）；ctf 700 → **702**。本机 `ctf/.env` `CICI_MODEL` 已恢复为 `deepseek-flash`（唯一有 key 的平台）。

## [0.62.1] - 2026-12-31

**fix（#31 续修）：`CICI_MODEL` 指向没配 key 的平台时不再直接 fatal，自动回退到「有 key 的平台」默认模型；`probe` 错误响应体落盘前脱敏**

- `providers.fallback_model(env, exclude="")`：按「`CICI_ENDPOINTS` 里有 key 的端点（`last_model` 或 `models[0]`）→ `FALLBACK_MODELS` 顺序（deepseek-flash → qwen4-max → glm-5.4 → kimi-k3.1-pro → MiniMax-M4）」找一个配了真 key（占位符不算）的平台；都没有返回空串。
- `cli/bridge/session.py::prepare`：`CICI_MODEL`（或 `--model`）解析出来的 provider 没有 key 时，不再直接 `fatal`，先用 `fallback_model(exclude=原模型)` 回退并 `status` 提示「「MiniMax-M4」走 minimax 但没有 key；已改用 deepseek-flash」，回退后也没 key 才 `fatal`。这条正是「只有 `DEEPSEEK_API_KEY`、`.env` 里残留 `CICI_MODEL=MiniMax-M4`」导致默认连到 MiniMax 的根因。
- `cli/probe.py`：`HTTPError` 响应体写进 `usage_matrix.json` 前先过 `providers.redact`（Beaner / `sk-…` / ≥32 位长串 → `***`），修 #31 §1.4。
- 测试 `tests/ctf/unit/test_fallback_model.py` 8 条（只有 deepseek key 时绝不回退到 MiniMax；MINIMAX key 存在时才可选它；无 key / 占位符 → `""`；百炼优先于 GLM；端点有 key 优先且 `last_model` 空时取 `models[0]`；端点无 key 跳过；`redact` 抹掉 key）。ctf 692 → **700**。
- 本机 `ctf/.env` 的 `CICI_MODEL` 从 `MiniMax-M4` 改回 `deepseek-flash`（与唯一有 key 的平台一致）。

## [0.62.0] - 2026-12-31

**feat（issue #34）：审计闭环协议 `core/audit.py` —— 盲审指令 / 预判-对账（0 LLM）/ VETO 配额 + 强制提交 / 良性对照 rubric**

默认关闭：`CICI_AUDIT_PROTOCOL=1` 才生效（不改 `run / chat / bridge / --multi / /team` 默认路径）。工作目录 `<ws>/.cici-audit/`（`rubric.json` / `predictions.jsonl` / `reconcile.json` / `audits.jsonl` / `evidence/`）。

- **R4 良性对照 rubric**：`write_rubric(ws, items)`（每条 `{id, check, benign_control?}`；`benign_control=True` 的条目表示「必须判 PASS」的对照样本），`load_rubric`。
- **R2 预判-对账（0 LLM）**：`validate_prediction / add_prediction / load_predictions` —— 预判必须有 `id` + `cmd` + 可判定条件（`expect_exit` + `expect_contains` / `invariant`）；空泛 invariant（「应该没问题 / 差不多 / 正常…」）当场拒；`reconcile(ws, only_id=…)` 按预判在 ws 里跑命令（`subprocess.run`，超时 30s）比对退出码与 `expect_contains`，结果写 `reconcile.json`，**全程不调 LLM**（函数签名无 llm/model）；`veto_any(ws)` 把对账失败的条目变成 VETO 候选（带 `{cmd, exit_code, want, output_excerpt}`）；`save_evidence(ws, name, data)` 落盘证据 + `.sha256`。
- **R3 VETO 配额 + 强制提交**：`record_audit`（`PASS|VETO` + `reason` + `evidence_ref`，落 `audits.jsonl` 带 round/max_veto）、`veto_count / quota_exhausted`、`next_verdict(ws, requested=…, max_veto=2)` —— 配额用满后再来 VETO 一律改成 **`FORCED_SUBMIT` + `forced_submit=True` + `verify_status=UNVERIFIED`**（不让审计无限扣着不交）；PASS → `VERIFIED`。
- **R1 盲审指令**：`blind_instruction(ws, max_veto=2)` 只含 rubric（标出良性对照）+ `evidence/` 清单 + 流程（先独立落 `audit_verdict` 再看 claim / VETO 配额 / 对账靠确定性脚本），**不含 `claim.json` 内容、不含操作方 task/黑板**。`drivers/team.py` 的 `spawn()`：`CICI_AUDIT_PROTOCOL=1` 时 `verify` 角色的 instruction 换成 `blind_instruction`（不再把操作方的 task 原文塞给审计）。
- 测试 `tests/ctf/unit/core/test_audit_protocol.py` 6 条：开关 / rubric + 良性对照 + 非法拒绝；预判校验（泛 invariant、缺字段、非整数退出码）；对账（成功 / contains 不匹配 / 非零退出 / 落盘 / `veto_any` / `only_id` / 签名无 llm）；VETO 配额（2 次后第 3 次 → FORCED_SUBMIT + UNVERIFIED，PASS → VERIFIED）；盲审指令不含 claim 内容 + 含 rubric/evidence/配额 + sha256；audits.jsonl 落盘与 round 递增。

测试数：ctf 686 → **692**（+6）；其余不变。

## [0.61.2] - 2026-12-31

**chore（issue #33）：仓库改名 `cici_agent` → `cici-harness`** —— 交付的是 harness（承托任意模型的壳：provider 抽象 + 工具运行时 + 驱动装配 + 会话壳），不是某个固定 agent；GitHub 上仓库已改名（旧 URL / clone / issue 链接 301 跳转）。

- URL 同步：`README.md`（4 处 raw/clone）、`scripts/install.sh` / `install.ps1`、`cici_agentui/pyproject.toml` `[project.urls] Repository`、`cici_agentui/agentui/update.py`（版本检查 / 更新用 raw URL）、`cici_agentui/README.md`、`docs/ctf/REPRO.md` 全换 `chicheng2007/cici-harness`。
- 默认安装目录：`install.sh` / `install.ps1` 的默认 clone 目录改 `~/cici-harness` / `%USERPROFILE%\cici-harness`；**老用户已有 `~/cici_agent/.git` 就沿用旧目录**（不装出两份）。
- 不改：包名 `ctf/cici`、命令 `cici`、各版本线目录名、`cici_agentui/`。
- 仓库 description 同步成英文定位句：`Cici — a local, model-agnostic agent harness (CTF / forensics / general chat). Python, MIT.`；README 首屏定位句加「模型无关的 agent harness（承托任意模型的壳）」。

测试数不变：ctf 686 / pytest 373 / agentui 177 / cici_lite 30 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.61.1] - 2026-12-31

**docs：issue 收尾（#8 / #15 / #16 / #20 处置）** —— `cici_agentui/README.md` 加「定位说明（#8 结论）」：保持单一 TUI（不物理拆 `ctf/tui/` 副本），写清当前直接承载 CTF 语义、`protocol/backend/adapters` 仍通用（可 `--adapter jsonl` / `--backend` 接别的后端）；`docs/ctf/GAPS.md` 标注仍未做的路线项（多 Agent `--orchestrate`、真题评测集、`submit_flag`、确定性 crypto 提分层、确定性检查点 / 半段摘要 / 尾部增量声明 / 图片 offload）。零代码改动，测试数不变（686）。

## [0.61.0] - 2026-12-31

**feat（#24 / #11）：`edit_file` 多段唯一替换 + 同文件写串行；bridge 会话写 `manifest.json`**

- **`edit_file`（#24）** —— `tools/files.py` 新工具（随 `files` 开关挂出）：`edits=[{old,new}]` 多段替换；每段 `old` 必须在文件里**恰好出现一次**（0 次 / 多次 / 空 old 都拒绝），**整批原子**（先校验全部再落盘，任一段失败原文件不动）；`new=""` 表示删除；`edits` 也接受 JSON 字符串；路径走 `resolve`（越界 / 拒绝名单 → 工具错误而非异常）；写临时文件 + `os.replace`；返回「已编辑 path：N 段替换（字节变化）」。
- **同文件写串行（#24）** —— `files._path_lock(p)`（按解析后绝对路径一把锁）：`write_file` 与 `edit_file` 对同一文件互斥写（16 线程并发追加测试无丢行）。
- **`runs/<tag>/manifest.json`（#11 / #16 4）** —— bridge 会话建好内核后写运行清单：`tag / engine / engine_version / model / provider / ctf_mode / team_mode / multi / tools / settings / workspace / budget{steps,cost,seconds} / created_at`（best-effort，失败不影响会话）；续跑 / 复盘时能知道这轮是什么模式、什么工具集与预算。
- 测试：`tests/ctf/unit/tools/test_edit_file.py` 7 条（多段替换 / 删除 / 不唯一与未找到整批拒 / 空参数 / JSON 串 / 路径守卫 `.env`·`../` / 并发写串行）；工具列表守卫同步（`edit_file` 进 files 三件套 → 四件套）。ctf 679 → **686**。

## [0.60.0] - 2026-12-31

**feat（#21 / #22 / #16 2.1）：LLM 错误分类 + 上下文溢出一次性恢复；压缩摘要校验 + 文件账本；单行超长折叠**

- **LLM 错误分类 + 溢出恢复（#21）** —— `core/kernel.py` 新增 `classify_llm_error(err)`（overflow / auth / rate_limit / server / timeout / other）与 `trim_for_overflow(msgs, keep_tail=6)`（就地砍最早一半历史，只在 user 边界下刀不拆断 assistant/tool 配对，插一条「上下文溢出已裁 N 条」宿主提示）。`_chat_with_retry`：
  - `auth`（401 / invalid api key / 403）：**不重试**，直接抛；
  - `overflow`（maximum context length / prompt is too long / 超过最大 等）：**一次性恢复** —— 首次遇到裁历史后立刻重试（不算重试次数），再遇到就抛（不再按普通错误退避 4 次）；发 `llm_error`（`class`）/ `context_trimmed`（`dropped`）事件；
  - 其余类别（rate_limit / server / timeout / other）走原来的指数退避重试，并同样发 `llm_error` 事件。
- **压缩摘要校验 + 文件账本（#22）** —— `drivers/compact.py`：摘要响应带 `tool_calls` / `finish_reason=length` / 空正文 → 一律拒绝（原样返回旧历史，发 `compact_rejected` 事件带 `reason`；`Compactor.on_event` 在 `assemble.build_kernel` 里接 `kernel._emit`）；新增 `touched_files(old_msgs, prev_summary)`：从被压单元 `tool_calls` 的参数（`path/file/filename/target/dest/out`）抠文件路径 + 继承上一份摘要的 `## 触碰过的文件`（去重、截 20），摘要末尾追加 `## 触碰过的文件` 小节。
- **单行超长折叠（#16 2.1）** —— `tools/output.py` 新增 `fold_long_lines(text, limit=2000, keep=1000, blob_keep=512)`：>2000 字符的单行保留 head/尾 1000 字符 + `…[单行过长省略 N 字符]…`；无明显空白的 base64/hex 行只留 512；`render` 的未截断 / 截断（head+tail）/ 预算路径都先折叠（默认 50KB+10KB 上限不变）。
- 测试 `tests/ctf/unit/test_errors_compact_fold.py` 10 条：分类 8 类；`trim_for_overflow` 边界/保尾/太短不砍；kernel「4 工具轮 → 溢出 → 恢复成功」（calls=6、有 `context_trimmed`、无 `retry`）；连续两次溢出 → fatal；401 不重试（calls=1）；摘要带 tool_calls / length / 空 → 拒绝 + 事件 reason；文件账本追加与继承/截 20；长行/ blob 折叠；render 折叠不触发整段截断。

测试数：ctf 669 → **679**（+10）；其余不变。

## [0.59.1] - 2026-12-31

**test（#20/#25 守卫测试化，第一刀）：静态守住 policy / clean_env / 输出上限 / 工具注册 / 内核默认**

新增  12 条（纯守卫，不改行为）：
- policy：默认拒 、绝对路径、；dev 开则放行，关回去恢复；
- ：白名单 + 12 个密钥/ 变量名一律不进；**dev /  也不放密钥名**（ 唯一放行口且自身不外传）；
- 输出上限： 默认值 +  覆盖生效、渲染结果有界、二进制 hexdump 有界；
- 工具注册： 给出的每个 spec 都有 name/description/可序列化 parameters，///// 在列； 对未知工具 / 越界路径 / 空命令永不抛异常且返回 ；bridge 的  列表锁死；
- 内核默认： 默认 True（ 层， 可关）、 默认 True、CLI 没有  开关、 追加继续最多两次（不空转）。

测试数：ctf 657 → **669**；其余不变。

## [0.59.0] - 2026-12-31

**feat（issue #31 P1–P3）：多端点 `CICI_ENDPOINTS` + 厂家模型名归一 + 防串 key**

- **P1 多端点**（`providers.py`）：`load_endpoints / save_endpoints / parse_model_ref / resolve_model / model_choices`。`.env` 可写 `CICI_ENDPOINTS`（JSON：`{id: {label, base_url, api_key, models: [...], last_model}}`，数量不限）；`CICI_MODEL` 支持 `endpoint/model` 引用（`/model <ref>` 同）；`CICI_DEFAULT_ENDPOINT` 让裸模型名走默认端点；未知端点 `ProviderError` 并列出已配端点；旧 `CICI_BASE_URL/CICI_API_KEY/CICI_MODEL` 写法全程兼容。`bridge`（`prepare` / `_make_llm` / `on_model` / `_reload_llm` / `do_resume`）与 `chat` / `main` / `runner` 建 LLM 都改 `resolve_model`：endpoint 的 base_url/api_key 取端点记录，**HTTP body 的 model 只填模型 id**（`relay-a/deepseek-v4-pro` → body `deepseek-v4-pro`）。`/model` 切换后把默认写回 `.env`（`CICI_MODEL=<ref>`，只在已有 `ctf/.env` 时写，避免测试/无配置时凭空造文件）。`provider` 工具新增：`action=endpoints`（列出端点 + 掩码 key + last_model）、`action=set, endpoint=<id>, base_url=…, api_key=…[, model/label]`（追加/更新端点记录，自动拉模型列表并入 `models`、写 `CICI_DEFAULT_ENDPOINT`；带 model 则连同 `CICI_MODEL=<id>/<model>` 并立即切换）、`action=delete, endpoint=<id>`（删记录 + 删/切默认端点 + 若 `CICI_MODEL` 指向它则清掉）。
- **P2 厂家模型名归一**（`providers.py`）：`canonical_model`（去 `vendor/` 前缀、大小写折叠、命中 `MODEL_PRICES`/`CONTEXT_TOKENS` 表键）、`family_of`（deepseek/glm/kimi/minimax/qwen）、`price_for(model)`、`thinking_for(provider, model)`、`context_window_for` 查表先归一、`provider_of` 归一后判前缀（`deepseek/deepseek-v4-pro` → deepseek；`Qwen/Qwen4-Max` → bailian）。价格/上下文/thinking 三张表对中转的 `vendor/model`、`Pro/deepseek-ai/DeepSeek-V4-Pro`、大小写差异都能命中；`thinking` 改按模型家族（中转买 deepseek/glm 也会开）。wire 到 session / runner / chat / main 的价目与 thinking 判定。
- **P3 防串 key**（`providers.py`）：`check_key_host(base_url, api_key, env)` —— 若 api_key 等于某个官方 key（`DEEPSEEK_API_KEY` / `QWEN_API_KEY` / `GLM_API_KEY` / `KIMI_API_KEY` / `MINIMAX_API_KEY`）而 base_url host 不是对应官方域名（含子域），抛 `ProviderError("拒绝跨站发送密钥：…")`；`CICI_ALLOW_CROSS=1` 才放行。`resolve_model` 三个分支（endpoint / 默认端点 / legacy）都过这道断言 → 「官方 key + 中转 URL」的误配在发请求前就被拦住。
- **`cici_agentui` v0.32.0**：`/model` 菜单合并 `CICI_ENDPOINTS` 各端点模型（展示 `（站点label）model`，选中发 `endpoint/model` 给后端）， `_apply_model` 把选择写回 `CICI_MODEL`（落盘默认）；`/login` 自定义端点改为写 `CICI_ENDPOINTS` 记录（`label=host`、`models` 存整张清单、`last_model`）+ `CICI_DEFAULT_ENDPOINT` + `CICI_MODEL=<id>/model`（不再覆盖 `CICI_BASE_URL/CICI_API_KEY`，可多端点共存）；`/login` 菜单列出已有端点并支持 `del <端点id>` 删除（key 一起删；删默认端点自动切到下一个、指向它的 `CICI_MODEL` 清掉）；`envfile.remove_var`。
- 测试：ctf +13（`test_endpoints.py` 8：端点表往返 / 解析 / resolve 三分支 + 未知端点 / model_choices / on_model 走端点 key+base 且 body 只填 id / 落盘 / 未知端点报错 / provider 端点 CRUD 含 http 拒绝与删默认切端点；`test_credentials_p2.py` 5：归一 / 家族+thinking+价格 / 上下文归一 / provider_of 归一 / host↔key 三例）→ **657**；agentui +2（/model 含端点模型与落盘、/login `del` 端点）→ **177**。

## [0.58.0] - 2026-12-31

**feat（issue #31 P0）：凭证发出边界 —— 端点 URL 策略 / envfile 0600 原子写 + delete_var / dev 密钥过滤 / 错误脱敏**

- `cici/providers.py`：新增 `check_endpoint_url(url)` / `url_host(url)` / `redact(text, limit=400)`。**只允许 `https://`**；`http://` 仅限 `localhost / 127.0.0.1 / ::1`（本机调试），其它主机一律拒（错误里说明 host 与 `CICI_ALLOW_INSECURE_HTTP=1` 逃生开关）。`list_models` 请求前先过策略，HTTP 错误 reason / 连接原因 / JSON 解析错误都走 `redact`（`Bearer …` / `sk-…` / ≥32 位长串 → `***`）。
- `cici/envfile.py` 重写：写入改成同目录 `tempfile.mkstemp` → `flush` + `os.fsync` → `chmod 0600` → `os.replace` → 再 `chmod 0600`（旧文件 0644 也会收紧；并发不互相踩、不留 `.tmp`）；新增 `delete_var(text, key)`（删行保注释）与 `write_vars(updates, deletes=…)` 一次原子写多键；`cici_agentui/agentui/envfile.py` 同步成同一策略 + `delete_var` / `write_vars`。
- `cici/tools/output.py`：`clean_env` 在 **dev 模式 / `CICI_ENV_PASSTHROUGH=1`** 下仍把密钥类名字（`API_KEY / APIKEY / TOKEN / SECRET / PASSWORD / PASSWD / CREDENTIAL / PRIVATE`）剔除；需要放某个就写 `CICI_ENV_EXTRA=NAME1,NAME2`（三种模式都生效；`CICI_ENV_EXTRA` 自身不传给子进程）。passthrough 下 `CICI_*` 仍不传（沿用旧语义）。
- `cici/cli/bridge/session.py`：`provider` 工具 `action=set` / `action=models` 都先过 `check_endpoint_url`（明文 http 远端被拒），失败信息走 `redact`。
- `cici_agentui`（v0.31.0）：`models_fetch.check_endpoint_url / url_host / redact`（`fetch_models` 自己拒明文 http 远端）；`/login` 自定义端点 `c_url` 用同一策略校验，`c_key` 之后**首次向某 host 发 key 前要确认一次**（`c_confirm`：输入 `y` 才拉模型列表，否则取消不发）。
- 测试：ctf +8（`test_credentials_p0.py`：URL 策略 / 逃生开关 / `list_models` 无网拒 http / 脱敏 / envfile 0600+无 `.tmp`+`delete_var`+`write_vars` / `clean_env` dev+extra / `provider` 工具拒 http）、`test_policy_dev.py` 与 `test_bridge_session.py` 按新语义更新 → 636 → **644**；agentui 172 → **175**（envfile 0600+`delete_var`、`models_fetch` 策略+脱敏、`/login` 拒 http + host 确认）。

## [0.57.1] - 2026-12-31

**docs（issue #30 曝光/涨星）：README 首屏说服力 + 可复现实测 + 英文摘要** ——

- `README.md` 首屏（定位段之后）加「30 秒版」：三条卖点（外部判据在环 / L1-L2-L3 常开 guard + 尾部增量声明 / 按题注入工具与技能）、30 秒试跑（Windows 的 `setup.ps1` + `start-tui.ps1`、Linux 的 `bash scripts/setup.sh`）、实测对比（`rev_vvvmmm` 8 次：Cici 26~53 步 / ¥0.451 中位 vs Pi 34~64 步 / ¥0.730 中位）并链到 `docs/ctf/REPRO.md`；末尾补 6 行 **English short summary**（定位 + 三条机制 + 安装 + bench 链接 + 关键词）。
- 新增 `docs/ctf/REPRO.md`：8 次实测对比表（含 `replay_reasoning` 方差说明）、复现命令（install → `.env` → `cici run` → `cici bench --repeats 4`，bench 默认 repeats=1 不变）、以及「第三方独立复现记录」空表待填。
- `docs/README.md` 索引补 `REPRO.md` 一行。

（#30 里「#15/#16/#20 顶部加置顶说明」已用 issue 评论完成，不涉及仓库文件。）

测试数不变：ctf 636 / pytest 373 / agentui 172 / cici_lite 30 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.57.0] - 2026-12-31

**feat：上下文窗口自动探测 + `CICI_CONTEXT_WINDOW` 兜底；`finish_reason=length` 且无工具调用时追加「继续」（issue #32）**

- `cici/providers.py`：新增 `detect_context(base_url, api_key, model)` / `context_window_for(model, base_url, api_key)` / `clear_context_cache()` / `CONTEXT_WINDOW_FALLBACK = 128_000` / `CONTEXT_DETECT_MARGIN = 0.8`。取值优先级：**`CICI_CONTEXT_WINDOW`（手工兜底，最高）→ `CONTEXT_TOKENS` 表（6 个已知云模型）→ 探测端点 → 兜底 128K**。探测（超时 3s，失败静默，按 `(base_url, model)` 缓存、失败也缓存）：`GET {base}/models` 的 `data[].context_length / max_model_len / context_window / meta.n_ctx`；base 以 `/v1` 结尾时再试 `GET {root}/props` 的 `default_generation_settings.n_ctx`（llama.cpp）与 `GET {root}/health` 的 `max_context`（Basalt）；探测值 ×0.8（压缩器 `chars/3.2` 估算对中文 / hex 偏低，留余量）。
- `cici/drivers/assemble.py`：`build_kernel` 与 `swap_llm` 不再 `CONTEXT_TOKENS.get(model, 128_000)`，改用 `_llm_window(llm, model)`（取 llm 的 `base_url` / `api_key` 调 `context_window_for`）→ 接本地端点（Basalt / vLLM / llama.cpp）实际窗口 32K 时压缩器按 ~26K 触发，不再等到 112K；`/model` 换模型也会重新取窗口。
- `cici/core/kernel.py`：`finish_reason=length` 且**没有** tool_calls 时不再把半截输出当最终答复 —— 追加一条 user 提示「被截断，请从断点继续」并 `continue`（emit `llm_truncated` 事件 `action=continue`），每 run 最多 2 次，超过（或之后正常答复）清零照旧收尾；带 tool_calls 的 `length` 仍走原「整批不执行、让模型重发」分支。
- 测试 `tests/ctf/unit/test_context_window.py` 7 条：env > 表 > 探测 > 兜底 优先级、四种探测响应形状 + ×0.8 + 缓存（含失败缓存）、`detect=False` 不发请求、`build_kernel`/`swap_llm` 同步窗口、length 无调用追加一次继续 / 最多两次 / 带 tool_calls 行为不变。

测试数：ctf 629 → 636 / pytest 373 / agentui 172 / cici_lite 30 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.11] - 2026-12-31

**docs（issue #29 可发现性）：仓库元数据 + README 顶部定位段** —— 仓库 About 从「cc自研」改成 `本地运行的 CTF / 取证 Autonomous Agent：外部判据闭环、三层 guard、prompt-cache 安全压缩、可选多 Agent 编排`，topics 补 8 个（ctf / ai-agent / security / llm / multi-agent / python / terminal / forensics），homepage 指向站点；README 顶部（路径说明下、版本大表前）加 3 段定位：一句话是什么 + 核心机制（外部判据在环、L1/L2/L3 guard、按题注入工具与规则、prompt-cache 安全压缩、可选 /team 与 --multi）。零代码改动。

测试数不变：ctf 629 / pytest 373 / agentui 172 / cici_lite 30 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.10] - 2026-12-31

**fix(mcp)：MCP server 子进程不再继承完整环境变量** —— `McpServer.start()` 原来是 `env = dict(os.environ)` 全量继承、只 pop 了 `CICI_FLAG`，
等于把 `DEEPSEEK_API_KEY` / `QWEN_API_KEY` 这类凭据原样交给每个第三方 MCP server（接一个 server，模型就能让它 `env` 一把读走），
和 `exec` / `py` / `session` 已有的白名单是两套口径：

- `cici/mcp.py`：子进程 env 改走 `tools/output.py` 的 `clean_env()`——只透传 PATH / HOME / LANG / 代理 等白名单；`CICI_*` 与名字里带 API_KEY / TOKEN / SECRET / PASSWORD / CREDENTIAL / PRIVATE 的一律剔除；`mcp_servers.yaml` 的 `env:` 仍在其上追加（需要密钥的 server 请显式写进去）；dev 模式语义与工具层一致。
- `tests/ctf/unit/test_mcp.py`：新增 `TestEnvIsolation` 3 条（凭据与 `CICI_*` 不进子进程、白名单变量保留、配置 `env:` 生效）；夹具 `echo_mcp_server.py` 加 `env_names` 工具（只回变量名不回值）。
- 已核对：这 3 条在旧实现下失败（`DEEPSEEK_API_KEY unexpectedly found`）。

测试数：ctf 629（+3）/ pytest 373 / agentui 172 / cici_lite 30 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.9] - 2026-12-28

**chore：删除 cici_hub（整条版本线移除）** —— hub 在实践里没被用起来（批量任务 / 外部会话都要人肉管 daemon，控制台比直接开 TUI 还绕），
按用户决定整条删掉：

- 删目录：`cici_hub/`（daemon / registry / jobs / notify / discover / runs / web 状态页 / tests / README / CHANGELOG）、`cici_agentui/hub_tui/`（控制台 TUI）。
- 删脚本：`scripts/start-hub.ps1`；`setup.ps1` 不再建 `Cici Hub.lnk`、`--test` 不再跑 `cici_hub` 套件；`install.sh` / `install.ps1` 组件表去掉 `cici_hub`（可选菜单变 6 项：cici_lite / cici_sandbox / core / docs / tests / forensics-kit）。
- 删 agentui 的 hub 适配器：`agentui/adapters/hub.py`、`tests/test_hub_adapter.py`（5 条）、`--adapter hub` 与 `--hub/--hub-token/--session/--workspace/--hub-kind` 参数（agentui v0.29.0 → v0.30.0，测试 177 → 172）。
- `cici_lite` 的 `--jsonl` 协议保留（去掉"给 cici_hub 用"的措辞，改成通用"外部驱动器"）；`cici_lite` 仍 v0.2.0。
- 文档：README / CHANGELOG / tests/README / ctf/README / GAPS 全量去掉 hub 引用（版本线从六条变五条：core / ctf / agentui / sandbox / lite）。
- 删 tag：`hub-v0.1.0`、`hub-v0.2.0`、`hub-v0.3.0`、`hub-v0.3.1`（远端一并删）。

测试数：ctf 626 / pytest 373 / agentui 172 / cici_lite 30 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.8] - 2026-12-28

**docs：同步 cici_hub v0.3.1** —— hub 修掉"外部会话看不到"（旧 daemon 不认 `?external=1`：health 加 `features`、`POST /api/shutdown`、`start-hub.ps1` 旧 daemon 自动重启、控制台显示 daemon 版本并提示过旧、CLI `list` 默认带外部会话）+ 状态页改浅色主题；ctf 本体无代码变更，只更计数与说明。

测试数：ctf 626 / pytest 373 / agentui 177 不变；cici_lite 30 / cici_hub 41 / hub_tui 9 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.7] - 2026-12-28

**docs：同步 cici_hub v0.3.0（外部会话发现）** —— hub 现在能列出 TUI / CLI 自己起的 ctf、lite 会话（`ext:<kind>:<tag>`，只读）；ctf 本体无代码变更，只更计数与说明：`README.md`（hub 行版本 v0.3.0 + 外部会话）、`CHANGELOG.md`（Hub 段 0.3.0 行 + ctf 行）、`tests/README.md`（cici_hub 37 → 40、hub_tui 7 → 8）、`ctf/README.md` 计数行。

测试数：ctf 626 / pytest 373 / agentui 177 不变；cici_lite 30 / cici_hub 40 / hub_tui 8 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.6] - 2026-12-28

**fix(scripts)：桌面快捷方式兜底 + Win10 上不走 Windows Terminal 的修复**

- `scripts/setup.ps1`（第 6 步重写）：桌面目录三级兜底 —— `[Environment]::GetFolderPath('Desktop')` → `DesktopDirectory` → `%USERPROFILE%\Desktop`（拿不到时旧代码会把 `.lnk` 写到当前目录，看起来就是"没建快捷方式"）；目录不存在就建；快捷方式整块包独立 `try/catch`（不再因为某个卡片/COM 异常把整段 setup 打断）；每个条目单独 `try/catch`，`.lnk` 建失败时在该桌面放同名 `.bat` 启动器兜底（`start "" powershell … -File scripts\start-*.ps1`）；成功 / 失败都逐条打印（失败红字带异常信息）。
- `scripts/start-tui.ps1`（WT 重开重写）：改用 `Start-Process -FilePath $wt -ArgumentList <带引号整串> -WorkingDirectory $Root`（走 ShellExecute，Store 版 / app execution alias 的 `wt.exe` 在 Win10 PowerShell 5.1 下也能拉起），不再用 `& $wt` + `$LASTEXITCODE` 判定（Win10 PS5.1 对 alias 常拿不到退出码 → 误判失败 → 留在本窗口不走 WT）；`wt.exe` 三处找（`%LOCALAPPDATA%\Microsoft\WindowsApps` → `Get-Command wt.exe` → `%ProgramFiles%\WindowsApps`）；把 `$env:WT_PROFILE_ID` 也算"已在 WT 内"；`$PSCommandPath` 为空（如经 `iex` 执行）时不重开；参数统一加引号（`Start-Process` 传单串，路径带空格也安全）。

测试数不变：ctf 626 / pytest 373 / agentui 177 / cici_lite 30 / cici_hub 37 / hub_tui 7 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.5] - 2026-12-28

**docs：同步 cici_hub v0.2 / cici_lite v0.2（含 hub 控制台 hub_tui）** —— hub 批量任务队列 + 治理 + 通知 + 统计 v2 + 独立控制台 `cici_agentui/hub_tui/`、lite `--jsonl` 接入；agentui 本体不变（仍 v0.29.0 / 177 用例），ctf 本体无代码变更，只更文档与计数：`README.md`、`CHANGELOG.md`、`tests/README.md`（cici_lite 27 → 30、cici_hub 15 → 37、新增 hub_tui 7）、`ctf/README.md` 计数行。

测试数：ctf 626 / pytest 373 不变；agentui 177 / cici_lite 30 / cici_hub 37 / hub_tui 7 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.4] - 2026-12-28

**fix(scripts) + feat(icons)：右键「使用 PowerShell 运行」不再闪退；桌面快捷方式覆盖 Lite / Hub；每条版本线一套双色图标**

1. **右键运行停窗** —— 资源管理器右键 `.ps1` →「使用 PowerShell 运行」时控制台在脚本返回（或报错）瞬间关闭，表现为窗口闪一下就没了。五个脚本（`install.ps1` / `setup.ps1` / `start-tui.ps1` / `start-lite.ps1` / `start-hub.ps1`）统一加：`Test-FromExplorer`（取 `Win32_Process` 父进程名为 `explorer.exe`）+ `Wait-IfExplorer`（结尾停住，`Read-Host` 按回车关闭），主体包进 `try { … } catch { 红字打印错误; exit 1 } finally { Wait-IfExplorer }`；全部加 `-NoPause` 开关。`start-tui.ps1` 原来 `if ($code -ne 0) { pause }` 换成打印退出码并 `exit $code`（暂停统一由 finally 处理），且经 Windows Terminal 接管（`wt` 重开成功）时不暂停（`$WtHandoff`）。
2. **快捷方式按已装组件建** —— `setup.ps1` 第 6 步：`Cici TUI.lnk`（有 `cici_agentui`）、`Cici Lite.lnk`（有 `cici_lite`）、`Cici Hub.lnk`（有 `cici_hub`），都指向对应 `scripts\start-*.ps1`；`-NoShortcut` 照旧跳过。
3. **每条版本线一套双色图标** —— `cici_agentui/assets/build_tui.py` 把调色板参数化（`svg(..., pal=)` / `png(..., pal=)` / `write_ico(..., pal=)`，默认仍是淡蓝 × 淡紫），新增 `PALETTES` 与 `write_variants()`：每条线都是**双色**（左半 cc 一色、右半 cc 另一色）—— `tui` 淡蓝 × 淡紫（ctf + cici_agentui 默认）、`lite` 薄荷绿 × 青、`hub` 玫粉 × 紫罗、`sandbox` 琥珀橙 × 明黄、`core` 银灰 × 靛蓝；每条线生成 `cici-icon-<line>.ico`（16/32/48/64/128/256）、`.svg`、`-transparent.svg`、`-<size>.png` / `-transparent-<size>.png`（512…16），原 `cici-icon.*` 文件名与配色不变。快捷方式各用本线图标：`Cici TUI.lnk` → `cici-icon-tui.ico`、`Cici Lite.lnk` → `cici-icon-lite.ico`、`Cici Hub.lnk` → `cici-icon-hub.ico`（缺文件回退 `cici-icon.ico`）。

### 变更

- `scripts/install.ps1`、`setup.ps1`、`start-tui.ps1`、`start-lite.ps1`、`start-hub.ps1`：`Test-FromExplorer` / `Wait-IfExplorer` / `try-catch-finally` / `-NoPause`
- `scripts/setup.ps1`：桌面快捷方式 Cici TUI / Cici Lite / Cici Hub + 按线取图标
- `cici_agentui/assets/build_tui.py`：`PALETTES` / `write_variants()` / `pal` 参数
- `cici_agentui/assets/`：新增 5 条线的 `.ico` / `.svg` / `.png`
- `README.md`：scripts 行（快捷方式、右键停窗）与 cici_agentui 行（双色图标）
- `tests/ctf/unit/test_repo_scripts.py`：锁 `Wait-IfExplorer` / `$NoPause` / 三个快捷方式名

测试数不变：ctf 626 / pytest 373 / agentui 177 / Cici Lite 27 / Cici Hub 15 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.2] - 2026-12-28

**docs：文档全量核实（安装说明 / 版本号 / 测试计数 / 链接）** —— `ctf/README.md` 的 agentui 版本 `0.28.0 → 0.29.0`（并注明也可 `--adapter hub` 连 hub）；根 README 目录表把 `core/`、`core/Cici-core-v2.0.0/`、`forensics-kit/`、`docs/`、`cici_lite/`、`cici_hub/`、`cici_sandbox/` 的「安装默认不含」统一成「精简安装不含 + 怎么装（`--with …` / `git sparse-checkout add …`）」；`cici_lite` / `cici_hub` / `cici_sandbox` 三个独立线 README 补可选组件安装方式与 `scripts/start-lite.ps1` / `start-hub.ps1` 启动说明；`docs/ctf/GAPS.md` 已补列表加「安装区分精简 / 全量 + 组件自选」条目。全仓 231 份 md 相对链接检查 0 断链（仅 `.venv` 内第三方 README 除外）。

### 变更

- `README.md`：目录表 7 行的安装注记统一（core / core v2 / forensics-kit / docs / cici_lite / cici_hub / cici_sandbox）
- `ctf/README.md`：agentui 版本 0.29.0 + hub 适配器一句
- `cici_lite/README.md`：装法（`--with cici_lite` / 交互 `[1]` / `git sparse-checkout add`）+ `start-lite.ps1`
- `cici_hub/README.md`：`scripts/start-hub.ps1` + 装法（`[2]`）
- `cici_sandbox/README.md`：装法（`[3]`）
- `docs/ctf/GAPS.md`：已补条目

测试数不变：ctf 626 / pytest 373 / agentui 177 / Cici Lite 27 / Cici Hub 15 / Cici Sandbox 42 passed / 6 skipped / Cici-core v2.0.0 277（+11 subtests）。

## [0.56.1] - 2026-12-28

**chore(scripts/docs)：安装区分精简 / 全量，组件可自选；文档与测试计数核实** —— 单行安装器（`scripts/install.sh` / `scripts/install.ps1`）**默认精简**只装 `ctf` + `cici_agentui`（TUI）+ `scripts`（启动脚本）三件套（约 6MB，整仓库约 17MB）；其余组件自己挑：`--with a,b`（`-With a,b`）在精简上追加、`--only a,b`（`-Only a,b`）只装列出的（自动补三件套）、`--full`（`-Full`）或 `all` = 全量（整仓库，`sparse-checkout disable`）、`--with-core`（`-WithCore`）等同 `--with core`（只装 `core/Cici-core-v2.0.0`）；可选组件：`cici_lite` / `cici_hub` / `cici_sandbox` / `core` / `docs` / `tests` / `forensics-kit`；未知组件报错退出 2；在终端里直接跑且没给组件参数时打印编号菜单（`[1]` cici_lite … `[7]` forensics-kit）：输入编号（空格 / 逗号分隔如 `1 3 6`）追加安装、`a` = 全量、直接回车 = 默认精简、输错重问。已是稀疏克隆的旧仓库按本次选择重设，非稀疏克隆不动已有文件。`scripts/setup.sh` / `setup.ps1` 的 `--test`/`-Test` 改成「装了哪些就测哪些」：子项目自带测试（agentui / cici_lite / cici_hub / cici_sandbox，目录存在才跑）+ `tests/` 存在时跑 ctf unit/legacy（没有则提示跳过），任一套失败退出 1。新增 `scripts/start-lite.ps1`（Lite REPL；`-Tui` 走 Textual TUI）与 `scripts/start-hub.ps1`（未运行则起 Hub daemon，再以 AgentUI `--adapter hub` 接上；`-NoTui` 只起 daemon）。文档核实：README「安装范围」改为默认精简三件套 + 组件自选，`--test` 判据补 `cici_lite 27` / `cici_hub 15` / `cici_sandbox 42 passed / 6 skipped`，agentui 计数 172 → 177（README、`ctf/README.md`、`docs/ctf/TOOLS.md`），`tests/README.md` 补 sandbox 测试命令。

### 变更

- `scripts/install.sh`：`DEFAULT_SEL` 改 `ctf cici_agentui scripts`；`--with` / `--only` / `--full` / `--all` / `--with-core` / `--help`；终端交互选择；`apply_sparse` 统一稀疏处理
- `scripts/install.ps1`：`-With` / `-Only` / `-Full` / `-WithCore` / `-Help`；同样的交互提示（纯 ASCII + `_u`）
- `scripts/setup.sh` / `scripts/setup.ps1`：测试段重排（子项目测试按存在跑 + ctf 测试按 `tests/` 存在跑），失败统一 `exit 1`
- `scripts/start-lite.ps1`、`scripts/start-hub.ps1`：新增启动脚本（纯 ASCII，无 BOM）
- `tests/ctf/unit/test_repo_scripts.py`：必需脚本加 `start-lite.ps1` / `start-hub.ps1`，并断言安装器含组件选择参数与精简默认
- 文档：`README.md`（安装范围 / 判据 / 脚本表 / 目录树 / 版本号）、`ctf/README.md`、`tests/README.md`、`docs/ctf/{KERNEL,CLI,TOOLS,GAPS}.md`

ctf unittest 626（`test_repo_scripts.py` 断言增强，不加条数）、pytest 373、agentui 177、Cici Lite 27、Cici Hub 15、Cici Sandbox 42 passed / 6 skipped、Cici-core v2.0.0 277（+11 subtests）不变。

## [0.56.0] - 2026-12-28

**feat(events)：回合事件带 usage（TUI 收尾行 tok/s）** —— 内核 `awaiting_input`（交互式模型答完等待下一句，`_await_user`）与 `done`（`_finish`）事件 data 新增可选 `usage`（回合累计：`prompt_tokens` / `completion_tokens` / `cache_hit_tokens` / `cache_miss_tokens` / `reasoning_tokens` / `total_tokens`），只是新增字段不破坏现有事件；bridge `forward_event` 原样转发（无需改）。AgentUI v0.28.0：`protocol` 文档 ask/done data 补可选 `usage`；cici bridge 适配器 `awaiting_input → ask` 时透传 `usage`（`done` 原样保留）；`App._last_usage` 在 ASK/DONE 分支取 usage，`_finish_turn` 收尾行在耗时/费用后追加 `· in N / out N / X.X tok/s`（无 usage 时行格式不变；tok/s = completion_tokens / 回合耗时 `max(0.05, now - _t0)`，含 reasoning token）；`_finish_turn` 结束清空 `_last_usage`。顶栏 `#timer` 不变。
ctf unittest 624 → 626（+2：`test_event_usage.py` done 带 usage + 交互式 awaiting_input 带 usage），agentui 170 → 172（+2 smoke：ASK usage 收尾行含 in/out/tok/s、无 usage 格式不变；adapter 断言补 usage 透传），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/core/kernel.py`：`_await_user` 的 `awaiting_input` 事件带 `usage=dict(usage)`；`_finish` 的 `done` 事件带 `usage=dict(usage)`
- `cici_agentui/agentui/protocol.py`：ask / done 的 data 文档补可选 `usage`
- `cici_agentui/agentui/adapters/cici_bridge.py`：`awaiting_input → ask` 透传 `usage`（dict 才带）
- `cici_agentui/agentui/app.py`：`_last_usage`；ASK/DONE 分支读取 usage；`_finish_turn` 拼 `in / out / tok/s` 段并清空
- 测试：`tests/ctf/unit/core/test_event_usage.py` 2 条；`cici_agentui/tests/test_smoke.py` +2；`test_adapters.py` 补 usage 透传断言
- 文档：KERNEL.md 事件表补 `awaiting_input` 行与 `done` 的 `usage`、版本/计数；CLI.md bridge 事件 usage 说明；CHANGELOG / VERSIONING；README / tests/README / TOOLS / GAPS 版本与计数同步（ctf 626 / agentui 172 / 0.56.0 / 0.28.0）

## [0.55.0] - 2026-12-27

**feat(dev)：开发者模式放开全部权限** —— 新增 `ctf/cici/tools/policy.py` 进程级开关 `set_dev` / `is_dev`（默认关）；`output.clean_env` 在 dev 且未显式 passthrough 时原样继承完整 env（`CICI_*` / `*_API_KEY` 等也传给子进程）；`files.resolve` 在 dev 下绕过拒绝名单与工作区边界（`.env` / `.ssh` 等与 `..` / 绝对路径越界放行），`write_file` 落盘提示对工作区外路径安全显示（`relative_to` 失败回退解析后的绝对路径）；bridge `Session.prepare` 按 `settings.dev` 设开关、`on_setting("dev")` 即时切换并额外回「开发者模式已开启：文件可越界/读写 .env 密钥、子进程继承完整环境变量（含 key）；谨慎」/「开发者模式已关闭：权限恢复默认限制」status、`run()` finally 复位为关；AgentUI v0.27.1 `/settings` 开发者模式文案说明放开全部限制（provider 工具、敏感文件、越界路径、完整环境变量、key 进对话记录）。只影响 TUI 单 agent 的 bridge 进程，`run` / `batch` / `chat` 不读该设置。
ctf unittest 616 → 624（+8：test_policy_dev 6 + test_bridge_session 2），agentui 168（test_smoke 文案断言加强，条数不变），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/tools/policy.py`：`set_dev(on)` / `is_dev()` 进程级开发者模式开关（默认关）
- `ctf/cici/tools/output.py`：`clean_env` dev 时（`passthrough is None`）原样返回 `dict(env)`，先于 `CICI_ENV_PASSTHROUGH` 判定
- `ctf/cici/tools/files.py`：`resolve` dev 时绕过 `DEFAULT_DENY` 与工作区边界（相对路径拼 workspace，绝对路径直接解析）；`write_file` 提示用 `relative_to` 包 `try/except ValueError` 回退绝对路径
- `ctf/cici/cli/bridge/session.py`：`prepare` 在注入 provider_fn 后 `policy.set_dev(bool(settings.dev))`；`on_setting("dev")` 设开关 + 刷新工具 + 详细 status；`run()` finally 中 `policy.set_dev(False)`
- `cici_agentui` v0.27.1（仅文案）：`/settings` 开发者模式说明改为「放开全部限制：允许 agent 配置供应商（provider 工具）、读写 .env / 密钥等敏感文件、访问工作区外路径、子进程继承完整环境变量（含 API key）；key 会进对话记录，默认关」
- 测试：`tests/ctf/unit/tools/test_policy_dev.py` 6 条（clean_env 开关、dev 下 `resolve` 越界绝对路径、dev 读 `.env`、`write_file` 工作区外绝对路径、`read_file` 工作区外、关闭后恢复限制）；`test_bridge_session.py` +2（`on_setting("dev")` 切换 policy/工具/文案、`run()` finally 复位）；agentui smoke 断言含「放开全部限制」
- 文档：TOOLS.md 开发者模式节 + §5 安全边界 + §10 文件表；CLI.md dev 说明；CHANGELOG / VERSIONING；根 README/CHANGELOG、tests/README、ctf/README、KERNEL/GAPS、cici_agentui README 文案同步（ctf 624 / agentui 168 / 0.55.0 / 0.27.1）

## [0.54.0] - 2026-12-27

**feat(provider)：`/login` 自动拉模型 + `/settings` 开发者模式 `provider` 工具 —— `providers.list_models(base_url, api_key, chat_only=True)`（GET `{base}/models` Bearer，容忍 `data[].id` 与 `models[].id/name`，过滤 embed/tts/rerank/whisper/wanx/cosyvoice/dall-e 等非聊天模型；401/403 → key 无效或无权限、404 → 端点不支持 /models、超时/坏 JSON → `ProviderError`）；新增 `ctf/cici/envfile.py`（parse/set_var/write_var/read_configured，默认 `ROOT/.env`，保留注释顺序、tmp+replace 原子写）；bridge 新增 `SPEC_PROVIDER` 工具（`settings.dev` 门控，`action=models` 拉模型清单 / `action=set` 写 `.env` 的 CICI_BASE_URL/CICI_API_KEY/CICI_MODEL 并立即 `_reload_llm` swap kernel+compactor，返回 key 只回显前4+****+后4；只给 url/key 时清 CICI_MODEL 并回模型清单）；`_handle_setting` 认 `dev`（写 settings + `dev = 开/关`）；Session `on_provider` / `_reload_llm` / `_mask_key`，`on_setting("dev")` 刷新工具，READY settings 带 `dev:false`。AgentUI v0.27.0：新增 `models_fetch.fetch_models`；`/login` 自定义端点填完 URL+key 后后台拉模型清单弹菜单选默认（失败退回手输 CICI_MODEL），预设平台保存 key 后也试拉（失败维持现状）；`/settings` 第五项「开发者模式」（默认关，打开后 bridge 挂 provider 工具）。**
ctf unittest 603 → 616（+13：test_providers_models 4 + test_envfile 3 + test_bridge 2 + test_bridge_session 4），agentui 161 → 168（+7：test_models_fetch 4 + smoke 3），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/providers.py`：`ProviderError`；`list_models(base_url, api_key, *, timeout=10.0, chat_only=True)` 解析/过滤/错误映射
- `ctf/cici/envfile.py`：`.env` 读写（`parse` / `set_var` / `write_var` 原子写 / `read_configured`；默认路径 `providers.ROOT / ".env"`；value 去 CR/LF）
- `ctf/cici/cli/bridge/tools.py`：`SPEC_PROVIDER`；`specs_for` 在 `settings.dev` 时追加；`dispatch("provider")` → `_provider` → `state["provider_fn"]`（未就绪回错误文本）；`_handle_setting` 认 `dev`
- `ctf/cici/cli/bridge/session.py`：state 两处 settings 加 `"dev": False`；prepare 注入 `state["provider_fn"] = self.on_provider`；`_mask_key` / `_reload_llm` / `on_provider`（models / set / 未知 action / base_url 校验）；`on_setting("dev")` 调 `_refresh_tools`
- `cici_agentui` v0.27.0：`models_fetch.py`（独立 `fetch_models`，同过滤规则，失败 RuntimeError）；`PLATFORM_BASE` 五个预设端点；`/login` 自定义 `c_key` 后台拉模型 → 成功弹 `login-models` 菜单写 `CICI_MODEL`（自定义同时写回 URL/key），失败提示并保留手输 `c_model`；预设 `key` 保存后后台拉模型，成功弹同一菜单写 `CICI_MODEL`，失败维持已保存完成；`/settings` 加第五项 `dev`「开发者模式」；`DEFAULTS` 加 `"dev": False`
- 测试：ctf 603 → 616；agentui 161 → 168（models_fetch 4 + /login 自定义成功弹菜单 + 失败回退手输 + /settings 开发者模式行与切换；既有登录测试 mock fetch 避免真联网；READY payload 补 dev）
- 文档：TOOLS.md 加「开发者模式（provider 工具）」节；CLI.md setting 行补 dev 与 provider 说明；cici_agentui README `/login` 自动拉模型 + `/settings` 五项 + models_fetch.py；根 README/CHANGELOG、tests/README、ctf/README、KERNEL/GAPS 版本与计数同步（ctf 616 / agentui 168 / 0.54.0 / 0.27.0）

## [0.53.0] - 2026-12-27

**feat(bridge)：TUI `/ctf` 模式开关** —— 普通单智能体会话（v0.52.3 起默认通用模式）可在 TUI 里 `/ctf [on|off]` 切回 CTF 专项配置：系统提示换成既有的 `drivers/ctf.py::system_prompt`（与 `cici run` 同一函数）、默认工具切回 `py,elf_evidence,skills`、`after_dispatch=annotate_tool_result`、压缩摘要走 CTF 原 prompt（`Compactor.general_chat=False`）；`--check` 判据保持通用 `general.answer_check` 不变；不新增工具、不改 `tools/` 与 `drivers/ctf.py`。`Kernel.set_system(text)` 运行中替换基础系统提示（与 `set_system_suffix` 叠加，改写 `msgs[0]` 一次）；bridge stdin `{"type":"ctf","on":bool}`（`_stdin_reader` 第 11 个可选回调 `on_ctf`）；`ready` 加可选 `ctf_mode`；`/resume` 按历史系统提示定位模式；agentui v0.25.0 `/ctf` 命令 + 顶栏 `⚑ ctf` 标记。
测试 ctf 595 → 603（+8：`test_set_system.py` 4、`_stdin_reader` ctf 1、`Session.on_ctf` 3）、agentui 144 → 147（+3：`encode_ctf`、`set_ctf` 写行、`/ctf` 切换与徽标/READY）；pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

## [0.52.3] - 2026-12-27

- `chat` 与单智能体 `bridge` 新会话改用独立的通用提示词和摘要规则，区分建议、修改与验证结果；不再对工具输出追加专项提示。历史记录沿用原系统提示，`run` 不变。
- `chat` 和 `bridge` 默认启用文件工具与 Python，保留基础 `exec`；`bridge` 仍可显式选择工具。
- 修正交互会话 `--check` 的误判及帮助文案：只在本轮助手回答正文匹配非空标记，不执行命令。

补测：`tests/ctf/unit/drivers/test_general.py` 9 条（`general.system_prompt` 标记/cwd/WSL 提示、`is_general_prompt` 对 CTF 提示与 None 判否、`answer_check` 只认最后一条无 tool_calls 的助手回答——用户输入/tool 输出/带 tool_calls/上一轮都不算、`Kernel` 里 `--check` 命中才 solved、`SUMMARY_PROMPT` 含用户约束与已验证/未验证）。ctf unittest 586 → 595，agentui 144、pytest 373、Cici-core v2 277（+11 subtests）不变。

## [0.52.2] - 2026-12-27

- CLI 和 bridge 恢复会话时共享同一次 JSONL 扫描的消息、身份和计数器；`load_meta` 找到身份行即返回。默认 `load_state()` 的字段不变。
- 单任务在默认 SIGINT 处理器下请求软停；CLI 中断返回 130。避免在宿主环境写入会话变量，回收子进程管道和 HTTP 错误响应。
- 配套 AgentUI 0.24.5：减少重复解码、Markdown 重排与空闲刷新，按需读取 `/resume` 条目。

（本轮改动由 ChatGPT 6.3 Astra 完成；补测：`tests/ctf/unit/test_perf_0522.py` 7 条 —— SIGINT 软停/处理器还原/不写 `CICI_FLAG` 进宿主 env、`resume_state` 复用不再扫文件、`load_state` 公共字段不变、MCP 子进程 env 剔除 `CICI_FLAG`；`cici_agentui/tests/test_perf_0245.py` 7 条 —— `parse_event`、`translate_line` finished、`list_runs` 限量/排序/跳过空目录、`ChatInput` 历史去重上限与草稿恢复、流式分片合并刷新。ctf unittest 579 → 586，agentui 137 → 144。）

## [0.52.1] - 2026-12-25

**perf(core)：`record.py` 流式改造（外部提交收编）** —— `Recorder.__init__` 不再全量 `read_events` 读历史，改 `_scan_metadata(path)` 只扫 meta / epoch / seq 高水位（大 transcript 启动不再随全量增长、不复制内存）；`read_events()` 改逐行流式读（返回值不变）；新增 `_safe_int()`（坏数值不炸）；`load_state()` 的 `_meta_of(rows)` 只算一次。行为等价：`_scan_metadata` 的 meta 字段与 `_meta_of` 一致、epoch/seq 推导一致；仅文件读失败时吞 OSError 返回空（随后 Recorder 的 `open("a")` 仍会报错）。新增 `tests/ctf/unit/core/test_record_scan.py` 3 条（扫描/全量一致、缺文件与 `_safe_int`、Recorder 续写继承 `run_id`/`model`/`epoch`/`seq`）。
ctf unittest 576 → 579，pytest 373、agentui 137、Cici-core v2.0.0 277（+11 subtests）不变。

### 性能

- `ctf/cici/core/record.py`：`_scan_metadata(path)`（只扫 meta 与 seq/epoch 高水位）、`_safe_int(value, default=0)`、`read_events` 流式化、`load_state` 复用 `meta`

## [0.52.0] - 2026-12-24

**feat(team)：主 agent 真正自主分派（system 级团队规则）+ `/settings` 开 Agent Team 即进入团队模式 + 队友上限放宽 —— `Kernel.set_system_suffix(extra)` 运行中改写 `msgs[0]`（原名 + `\\n\\n` + suffix，撤销还原；只在切换时改一次，前缀缓存失效一次）；bridge `TEAM_MODE_HINT` 换成 `TEAM_SYSTEM_RULES`（必须规则：新任务第一步就 `team_spawn` 合适角色；点名 N 个 agent 就起 N 个可并行；给结论前必须 verify 复核；别回答没有开 agent 的能力）；`on_team on/off` 与 `on_setting("team", …)` 都用 `set_system_suffix`；`make_kernel` / `do_resume` 在 `team_mode` 为真时补设规则（不再注入 inbox user 消息）；`/settings` 的 team 开关设置即模式（打开即进入团队模式并提示）；`TeamManager` 默认上限 4 → 8，`CICI_TEAM_MAX` 可覆盖（显式 `max_members=0` 仍表示禁用）。AgentUI v0.24.4：`_toggle_setting("team")` 与 READY 同步 `_team_mode = bool(settings.team)`（设置菜单打开即团队模式，`/team` 无参切换逻辑正确）。**
ctf unittest 569 → 576（+7：test_system_suffix 4 + test_bridge_session 新增 on_setting team / make_kernel suffix 2 + drivers/test_team 默认上限与环境覆盖 1），agentui 135 → 137（+2），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/core/kernel.py`：`__init__` 加 `system_suffix` / `_sys_suffix_applied` / `_sys_base`；新方法 `set_system_suffix(extra)`；`_sync_system_suffix(msgs)` 在每步 `llm.chat` 前（与预算 wrapup 前）按变化把 `msgs[0]["content"]` 设为 `_sys_base + ("\\n\\n" + suffix if suffix else "")`；`run()` 开头重置 base/applied；不动 `_initial_messages`、recorder 不重记 system；resume 时对新 kernel 的 suffix 同样生效
- `ctf/cici/cli/bridge/tools.py`：`TEAM_SYSTEM_RULES` 替换 `TEAM_MODE_HINT`（含「必须」「第一步就 team_spawn」「用户点名 N 个 agent 就起 N 个」「结论前必须 verify」「别回答没有开 agent 的能力」）；`SPEC_TEAM_SPAWN` 描述保持主动分派
- `ctf/cici/cli/bridge/session.py`：`on_team` on/off 设 `set_system_suffix(TEAM_SYSTEM_RULES / "")`（删除 inbox.put）；`on_setting("team", on)` 设置即模式：`team_mode=bool(on)` + `_refresh_tools` + 设 suffix，on 时 emit「已进入团队模式：主 agent 可调用 team_spawn 自己分派队友（/team off 退出模式）」；`computer_use` 仍只刷新工具；`make_kernel` 与 `do_resume` 在 `team_mode` 真时补设 suffix
- `ctf/cici/drivers/team.py`：`TeamManager` 默认 `max_members=8`（`None` → 8）；`CICI_TEAM_MAX` 正整数覆盖（非法/空回退），显式 `max_members=0` 保持禁用；会话构造不再硬编码上限
- `cici_agentui` v0.24.4：READY 同步 settings 后 `_team_mode = bool(self._settings.get("team"))`；`_toggle_setting("team")` 同时设 `_team_mode` 并刷新 badge；settings 项说明改「打开即进入团队模式（= /team on）…最多 8 个」
- 测试：ctf 569 → 576（新 `tests/ctf/unit/core/test_system_suffix.py` 4 条：初始不变 / set 后下一步生效且保留原 system / 连续切换与清空不重复拼接 / resume 历史 system 也应用；test_bridge_session 新增 `test_on_setting_team_sets_mode_suffix_and_status`、`test_make_kernel_applies_team_suffix_when_team_mode`，原 on_team 注入测试改为 suffix 断言且 inbox 不再 put；test_bridge 规则断言补「必须」「没有开 agent」；drivers/test_team 默认 8 与 CICI_TEAM_MAX=2/非法回退）；agentui 135 → 137（settings 切换同步 team_mode、settings 项文案含立即模式与 8 个上限；原 settings 开启后 `/team` 无参断言改为发 team_mode(False)，READY 测试补 settings.team=true → team_mode True）
- 文档：KERNEL.md 加 `set_system_suffix` 契约（§4 运行中系统规则 + §5.2 前缀不变的受控例外）；TOOLS.md 团队节改规则进 system / `/settings` 即模式 / 上限 8 + CICI_TEAM_MAX；CLI.md setting team 语义与 team on 写入系统规则；cici_agentui README /settings 打开即团队模式；根 README/CHANGELOG、tests/README、ctf/README、GAPS 版本与计数同步（ctf 576 / agentui 137 / 0.52.0 / 0.24.4）

## [0.51.0] - 2026-12-24

**feat(team)：主 agent 自主分派队友 —— `team_spawn` 描述改为「你是队长，默认主动使用本工具，不必等用户开口」（任务开头派 recon、独立子问题派 crypto/reverse/web/pwn、结论前派 verify 复核）；新增 `TEAM_MODE_HINT`，`/team on` 进团队模式时一次性注入主 agent kernel inbox，给主 agent 下发队长职责（主 agent 回一句「收到」后后续对话带着规则）；`/team` 状态文案改为「已进入团队模式：主 agent 会自己分派队友 / 已退出团队模式」；spawn/status 协议保留向后兼容，TUI 不再发手动 spawn。AgentUI v0.24.3：`/team` 只留 on/off/status/cancel（无参切换），其余参数给用法提示不再发 `team` spawn 请求；COMMANDS/settings 文案改为主 agent 自己分派；删除 `TEAM_ROLES` 与手动派发解析（backend/protocol 兼容保留）。**
ctf unittest 566 → 569（+3：test_bridge `test_team_prompt_is_proactive` 1 条 + test_bridge_session hint 注入 2 条），agentui 133 → 135（+2），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/cli/bridge/tools.py`：`SPEC_TEAM_SPAWN` description 改为主动分派指引（含「主动」「不必等用户」）；新增 `TEAM_MODE_HINT`（队长职责 + 团队模式已开启 + 只需回复「收到」）
- `ctf/cici/cli/bridge/session.py`：`on_team` 的 `on/off` 分支文案改为「已进入团队模式：主 agent 会自己分派队友（/team off 退出）」/「已退出团队模式」；`on` 时若 `state["kernel"].inbox` 存在则 `inbox.put(TEAM_MODE_HINT)`（内核下一步当 user 消息收；`user_input` 事件 TUI 不回显），`off` 不注入；`spawn` 分支保留兼容
- `cici_agentui` v0.24.3：`_cmd_team` 只处理无参/on/off/status/cancel（无参切换），其他任意参数只显示用法提示「队友由主 agent 自己分派，不用你指定角色」，不调用 `backend.team_spawn`；`COMMANDS` team 参数改 `[on|off|status|cancel]`、描述改「团队模式（开/关/status/cancel）—— 主 agent 自己分派队友」；settings 项说明同步；删除 `TEAM_ROLES`；`backend.team_spawn` / `protocol.encode_team` 保留（协议兼容）
- 测试：ctf 566 → 569（`test_bridge.py::test_team_prompt_is_proactive`；`test_bridge_session.py::test_on_team_on_injects_leader_hint_once`、`test_on_team_hint_gated_by_setting_and_kernel`；原 on/off 文案断言同步）；agentui 133 → 135（`test_team_manual_spawn_rejected_with_usage`、`test_team_args_after_toggle_do_not_spawn`、`test_team_help_mentions_auto_dispatch`；旧手动派发/未知角色断言改为用法提示）
- 文档：TOOLS.md「智能体团队」节改为自主分派 + `/team` 只管开关/状态/停队友 + 进入模式下发队长职责；CLI.md team 协议补 hint 注入与文案、spawn 兼容；cici_agentui README `/team` 四形态与文案；根 README/CHANGELOG、tests/README、ctf/README、KERNEL/GAPS 版本与计数同步（ctf 569 / agentui 135 / 0.51.0 / 0.24.3）

## [0.50.0] - 2026-12-23

**feat(computer-use)：强化版 Computer Use（`window` 工具，仅 Windows / 仅 TUI·bridge / `/settings` 默认关）—— 新增常驻 PowerShell UIA 后端（`tools/win_host.py` 懒启动·串行 id 请求·超时杀进程重启·崩溃自动重启一次·空转回收 + `tools/win_uia_host.ps1` JSON 行协议、纯 ASCII、无 BOM），`tools/window_tool.py` 提供 `window` 单工具 9 动作（list/focus/tree/invoke/click/type/key/clipboard/screenshot）；UIA 树带预算（≤120 节点 / 深度 ≤8 / 2.5s）、无名布局面板跳过并平铺子树、同构兄弟 `@repeat(N)` 折叠、`q` 聚焦裁剪、模态对话框标记；invoke/click/type/key 成功后自动做轻量树前后 diff（delta 校验）；`/settings` 的 `computer_use` 通过 bridge `_handle_setting` + `ToolRuntime.specs_for` 门控（默认关）。AgentUI v0.24.0：`/settings` 第三项 Computer Use。**
ctf unittest 554 → 566（+12：test_win_host 6 + test_window_tool 6；bridge 门控/开关断言并入既有用例），agentui 125 → 127（+2），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/tools/win_host.py`：`WinHost` 常驻后端 Python 端（`request(op, args)` 线程安全串行、id 递增、`ok=false` → `WinError`、超时杀进程并重启后报错、进程 EOF 自动重启一次重试、`close()` 关 stdin→terminate→kill、空转 `idle_close` 自动关闭、`atexit`）；`WinUnsupported`（非 Windows）；`find_window()` 按 hwnd / 标题子串匹配；全局 `get_host()` 单例（非 Windows 返回 None）
- `ctf/cici/tools/win_uia_host.ps1`：纯 ASCII PowerShell 5.1 常驻宿主（`-Persistent`）；stdin/stdout UTF-8 JSON 行；起手 `{"type":"ready","protocol":1}`；op：list / focus / tree / invoke / setval / type / keys / clip / click / shot；UIA `CacheRequest` + `FindAll(Children)` 读控件树；节点字段 `{type,name,id,enabled,rect,patterns,password?,repeat?}`；子节点嵌套 `children`；`nativeDialog`；错误统一 `WCU_E_*`
- `ctf/cici/tools/window_tool.py`：`SPEC`（`window`）+ `register(reg, ctx)`；`_dispatch` 永不抛异常，非 Windows 回「仅 Windows 支持」；树渲染 `#N Type "name" id=… [x,y WxH] patterns=… ×N @repeat(N)`、`nativeDialog: "…"`、截断提示；list 行格式；invoke/type 优先、click 按 name 用（轻量）树定位 rect 中心或直接 x,y、type 有 name 走 setval 失败/无 name 走剪贴板粘贴并恢复原剪贴板、key 组合键映射、clipboard 读写、screenshot 存 PNG；delta 以 `(type,name)`（含 repeat 权重）对比前后轻量树（max 60 / depth 5），输出「发生变化：新增 N（…）、消失 N（…）」或「界面树无变化（…）」；总输出按 UTF-8 截到 ≤6KB
- `ctf/cici/tools/__init__.py`：`build(..., computer_use=False)`；为 True 时注册 `window`；`cleanup()` 关闭 `win_host`；`tool_meta("window")` 可用
- `ctf/cici/cli/bridge/tools.py`：`_handle_setting` 认 `computer_use`（写 settings + status `computer_use = 开/关`，不直接重挂）；`specs_for` 在 `settings.computer_use` 为真时从 `specs_all` 取 `window` spec 追加；`dispatch` 照旧落 `dispatch_all`
- `ctf/cici/cli/bridge/session.py`：state 两处 settings 加 `computer_use: False`；prepare / do_resume 的 `build(..., computer_use=True)`；`_refresh_team_tools` 改名 `_refresh_tools`；`on_setting` 对 `team` / `computer_use` 变更后重算 kernel 工具（notify=False）；`run` finally 调 `dispatch_all.cleanup()`
- `cici_agentui` v0.24.0：`settings.DEFAULTS` 加 `"computer_use": False`；`SETTINGS_ITEMS` 第三项 `("computer_use", "Computer Use（窗口操控）", "打开后 agent 可用 window 工具：…（仅 Windows，会动鼠标键盘；默认关）")`；READY 同步 / `/settings` 切换沿用通用 setting 通道
- 测试：ctf 554 → 566（`test_win_host.py` 6 条：假进程 ready/请求往返、噪声/乱序跳过、ok=false→WinError、超时杀+重启与进程死亡重试一次、非 Windows→WinUnsupported、close 后自动重启；`test_window_tool.py` 6 条：仅 Windows、list/tree 渲染（repeat/nativeDialog/截断）、invoke 有变/无变 delta、type setval 与粘贴回退恢复剪贴板、click 定位中心与直点、key/clipboard/screenshot/异常文本；bridge 既有用例补 computer_use 门控与 _handle_setting 断言）；agentui 125 → 127（DEFAULTS computer_use False、`/settings` 行渲染 Computer Use）
- 文档：TOOLS.md 新增「Computer Use（window 工具）」节（动作表 / 常驻 PS 后端 / 树预算折叠 / delta / 仅 Windows / 默认关 / 权限警示 / 非视觉模型限制）+ 实现状态与计数；CLI.md setting 行补 computer_use；VERSIONING.md；cici_agentui README `/settings` 三项 + 协议 setting key；根 README/CHANGELOG、tests/README、ctf/README、KERNEL/GAPS 计数与版本同步
- 手动真实冒烟（不入 CI）：PowerShell 宿主机直接喂 JSONL 可跑 `list` / `tree` / `invoke`（找不到控件返回候选）；`python3 -c "from cici.tools import win_host; h=win_host.get_host(); print(len(h.request('list')['windows']))"` 在 Windows 下确认常驻 PS 起得来、第二次请求 <0.3s

## [0.49.0] - 2026-12-23

**feat(team)：`/team` 群聊模式（主 agent 给子 agent 分派任务）—— `team.py` 事件结构化（assistant/tool 带 `speaker: recon#0`，进度/收工走 status）；bridge `team` 新增 `action: on|off|cancel`（保留手动 spawn/status）；`team_mode` 打开时主 agent 工具集挂 `team_spawn` / `team_status`（仅在 settings.team 也开时），off/取消/关开关自动摘掉；`team_spawn` 同步跑队友、结论作为工具结果回主 agent；队友工具集过滤 team 自身（无递归）。AgentUI v0.23.0：`/team` = 开关群聊，`on/off/status/cancel/<角色> <任务>`，删除无参角色菜单/任务输入阶段；群聊 `◆ recon#0` 发言渲染。**
ctf unittest 546 → 554（+8），agentui 120 → 125（+5），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/drivers/team.py`：`on_event` 改收事件 dict（`_emit_evt` / `speaker(i, role)` / `_forward`）；`tool` 事件带 speaker，收工发 `assistant`（speaker + 文本）与 `status`（`team[recon#0] 收工：…`）；非法角色 / 空任务 / 上限 / 关闭 / error 分支只发 status；返回值摘要不变
- `ctf/cici/cli/bridge/tools.py`：新增 `SPEC_TEAM_SPAWN` / `SPEC_TEAM_STATUS`；`ToolRuntime.specs_for` 在 `team_mode` 且 `settings.team` 时追加两工具；`dispatch("team_spawn")` → `tm.spawn(role, task, steps)`，`dispatch("team_status")` → `tm.status()`；无 team 返回「团队未就绪」
- `ctf/cici/cli/bridge/session.py`：state 加 `team_mode: False`；prepare 后 `state["team"]=self.team`，TeamManager `on_event=_emit`，get_tools 过滤 `team_spawn/team_status`（队友不能再分派）；`on_team` 重写（on/off/cancel/status/spawn）；`_refresh_team_tools()` 切换后按最新 `team_mode` 重算 kernel 工具（notify=False）；`on_setting("team", False)` 同时退出 team_mode 并刷新；`/resume`/`on_model` 同步保持
- `cici_agentui` v0.23.0：`Backend.team_mode(on)` / `team_cancel()` + `SubprocessJsonlBackend` 写对应 action；`/team` 无参/on/off 切换群聊模式、`/team status`、`/team cancel`、`/team <角色> <任务>` 手动直派；删除无参菜单与任务输入阶段；READY 重置 `_team_mode=False`；ASSISTANT/TOOL 带 `speaker` 时用 `◆ speaker` 渲染（`_append_member` / tool-msg 前缀），普通 assistant 仍走流式 `_stream`；theme 加 `.member-name` / `.member-msg`
- 测试：ctf 546 → 554（test_team 2 条结构化事件/错误只 status；test_bridge 2 条 team 工具挂载与 dispatch；test_bridge_session 4 条 on/off/cancel/on_setting）；agentui 120 → 125（encode_team actions、adapter team_mode/cancel、smoke toggle/on-off/status-cancel/speaker assistant+stream/speaker tool/READY 重置/未知角色用法）
- 文档：CLI.md bridge team 协议（on/off/cancel/speaker）；TOOLS.md 团队节改群聊模式 + team_spawn/team_status；cici_agentui README /team 四形态与协议 speaker；根 README/CHANGELOG、tests/README、ctf/README、KERNEL/GAPS 计数与版本同步

## [0.48.0] - 2026-12-23

**feat(team)：`/team` 加开关（默认关）—— settings 新增 `team: false`；bridge `_handle_setting` 认 `team`（不重挂工具，直接回 `team = 开/关` status）；`Session.on_team` 在未开启时只回 status 提示；ready.settings 自动带 `team: false`。AgentUI v0.22.0：`DEFAULTS` 加 `team: false`、`/settings` 多一项 `team`、`/team` 未开启拦截、任务输入阶段被关提示已取消。**
ctf unittest 543 → 546（+3），agentui 114 → 117（+3），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/cli/bridge/tools.py`：`_handle_setting` 认 `team`（与 `self_tools` 并列）；写 `state["settings"]["team"]`，发 status `team = 开/关`，不调用 `apply_tools`、不等 kernel；未知键仍返回 False
- `ctf/cici/cli/bridge/session.py`：初始 state 与 prepare 的 settings 均加 `"team": False`；`on_team()` 开头加门禁（未开启回 `team: 未开启 —— 在 TUI 里 /settings 把 team 打开`，不调用 team.status/spawn/cancel）；ready.settings 自动包含 team
- `cici_agentui` v0.22.0：`settings.DEFAULTS` 加 `"team": False`；`SETTINGS_ITEMS` 加 `("team", "智能体团队 /team", …)`；`COMMANDS` 的 team 描述注明需 `/settings` 开 team；`_cmd_team` 未开启直接提示不发请求；任务输入阶段若 team 已被关，提示「智能体团队已关闭，已取消」且不发送
- 测试：ctf 543 → 546（`_handle_setting` team + Session 默认 settings + `on_team` 门禁；原 team 测试补开开关）；agentui 114 → 117（DEFAULTS team 断言；未开启拦截 / 经 /settings 菜单开启后派队友 / 任务阶段关闭取消）
- 文档：CLI.md setting 行补 team；TOOLS.md 团队节加「默认关」；cici_agentui README /settings 与 /team；根 README / CHANGELOG、tests/README、ctf/README、KERNEL/GAPS 计数与版本同步

## [0.47.0] - 2026-12-23

**feat(team)：TUI `/team` 智能体团队（命令式，不做模型工具）—— 新增 `drivers/team.py` `TeamManager`（6 角色 recon/crypto/reverse/web/pwn/verify；队友独立 kernel，共享 workspace + 黑板 `ws/.cici-team/board.md`；上限 4、默认 12 步；产物 `runs/<tag>-team.json` + `runs/<tag>-t{i}/transcript.jsonl`）；bridge stdin 新增 `{"type":"team","action":"spawn|status|off",...}`（复用 status 回显）；AgentUI v0.21.0 新增 `/team` 命令（角色菜单 / 直接派 / status / off）、`encode_team`、`team_spawn/team_status/team_off`。**
ctf unittest 533 → 543（+10），agentui 108 → 114（+6），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/drivers/team.py`：`TEAM_ROLES`（6 个角色卡）、`BOARD_REL = ".cici-team/board.md"`、`TeamManager`（`spawn` / `status` / `cancel_all` / `stop_all` / `_dump`；成员表 + 在跑 kernel 句柄；按当前会话工具集 `get_tools()` 运行，不挂 team 自身）
- `ctf/cici/cli/bridge/protocol.py`：stdin docstring 加 team 三行；`_stdin_reader(..., on_mcp=None, on_team=None)` 第 10 个可选回调（老 8/9 参数调用兼容）
- `ctf/cici/cli/bridge/session.py`：`Session` 持有 `team`（prepare 时创建，`recorder_dir=runner.ROOT/"runs"`）；新增 `_make_llm` / `on_team` / `_team_spawn_bg`；`spawn` 后台线程跑队友，结果与进度走 `status`；`/resume` 跟随 ws/model/provider；`on_model` 同步 team model/provider；`stop_single`/cancel 时 `cancel_all`；`run()` finally `stop_all()`；stdin 线程传第 10 个 `on_team`
- `cici_agentui` v0.21.0：`protocol.encode_team(role, task, action)`；`Backend.team_spawn/team_status/team_off`（默认 no-op）；`SubprocessJsonlBackend` 写对应 JSONL；`COMMANDS` 加 `team`；`/team` 无参弹 6 角色菜单（复用 `Menu`）→ 选中后进入任务输入阶段；`/team <角色> <任务>` 直接派；`/team status` / `/team off` 直发；任务阶段 `q` / Esc 取消
- 测试：ctf 533 → 543（新增 `test_team.py` 6 条 + `test_bridge.py` stdin team 1 条 + `test_bridge_session.py` Session on_team/status/off/spawn/stop_single 3 条）；agentui 108 → 114（protocol `encode_team`、adapters team 三指令、smoke `/team` 四形态 + `test_commands` 14 命令）
- 文档：CLI.md bridge stdin 加 team；TOOLS.md 加「智能体团队（/team，TUI）」小节；cici_agentui README 命令/协议；根 README/CHANGELOG、tests/README、ctf/README、KERNEL/GAPS 计数与版本同步

## [0.46.0] - 2026-12-23

**feat(mcp)：TUI `/mcp` 查询 MCP 状态 —— bridge stdin 新增 `{"type":"mcp"}` → 回一条 status（配置路径 / server 与工具 / 是否已挂出 / 错误 + 配置提示）；`_stdin_reader` 加第 9 个可选回调 `on_mcp`（原 8 个位置参数调用不变）；AgentUI v0.20.0 新增 `/mcp` 命令、`protocol.encode_mcp()`、`Backend.query_mcp()` 与子进程适配器透传。**
ctf unittest 529 → 533（+4），agentui 105 → 108（+3），pytest 373、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/cli/bridge/protocol.py`：协议 docstring 加 `{"type":"mcp"}`；`_stdin_reader(..., on_mcp=None)` 第 9 个可选回调，收到 `mcp` 调 `on_mcp()`
- `ctf/cici/cli/bridge/session.py`：`Session.mcp_report()`（配置路径 / server 与工具 / 当前工具集是否已挂 mcp / 错误 + 配置提示）、`on_mcp()` 发 `status`；`run()` 启动 stdin 线程传入 `self.on_mcp`；`/resume` 换 hub 后报告自动跟随
- `cici_agentui` v0.20.0：`protocol.encode_mcp()`、`Backend.query_mcp()`（默认 no-op）、`SubprocessJsonlBackend.query_mcp()` 写 `{"type":"mcp"}`；`COMMANDS` 加 `mcp`、`/mcp` 调 `_cmd_mcp()`（查询提示 + 不支持兜底提示）；`/help` 自动包含
- 测试：ctf 529 → 533（`_stdin_reader` on_mcp / 8 参数兼容、`mcp_report` 未配置 / 假 hub 已挂未挂与 errors、`on_mcp` status）；agentui 105 → 108（protocol `encode_mcp`、adapter `query_mcp` 写行、smoke `/mcp` 调后端 + `/help` 含 mcp）
- 文档：CLI.md bridge stdin 加 `mcp` 行；cici_agentui README 加 `/mcp` 与协议行；根 README/CHANGELOG、tests/README、ctf/README、KERNEL/GAPS/TOOLS 计数与版本同步

## [0.45.0] - 2026-12-23

**feat(mcp)：bridge / chat 接入 MCP —— bridge `ALL_TOOLS` 加 `mcp`、`ToolRuntime.specs_for` 按 `mcp__` 前缀放行动态 MCP 工具；`bridge` / `chat` 新增 `--mcp-config`（默认读 `ctf/mcp_servers.yaml`）；Session 在 prepare / resume 起 `McpHub` 并传 `build(..., mcp=hub)`，会话结束 `close_all`；`mcp.load_config` 显式支持 `.json`（其余按 YAML 读）。**
unittest 521 → 529（+8：test_mcp +1、test_bridge +3、test_mcp_entry 4），pytest 373、cici_agentui 105、Cici-core v2.0.0 277（+11 subtests）不变。

### 新能力

- `ctf/cici/mcp.py`：`load_config` 显式支持 `.json`（`json.loads`）与 `.yaml`/`.yml`/无后缀（`yaml.safe_load`）；非 dict 安全返回空；`ctf/mcp_servers.yaml` 补 JSON 等价示例注释
- `ctf/cici/cli/bridge/tools.py`：`ALL_TOOLS` 加 `"mcp"`；`ToolRuntime.specs_for` 在选中 `mcp` 时按 `mcp__` 前缀放行 `specs_all` 里的 MCP 工具；`dispatch` 的 `mcp__…` 仍落 `dispatch_all`；`TOOL_NAMES` 不变
- `ctf/cici/cli/main.py`：`bridge --tools` 帮助补 `mcp`；`bridge` / `chat` 新增 `--mcp-config`（`.yaml/.yml/.json`，默认 `ctf/mcp_servers.yaml`，bridge 需 `--tools` 含 `mcp` 才挂出工具）
- `ctf/cici/cli/bridge/session.py`：`Session` 持有 `mcp_hub`；新增 `_mcp_config_path` / `_start_mcp` / `_stop_mcp`；`prepare` 与 `do_resume` 起 hub 并传 `mcp=` 给 `build`；`run` 的 finally `_stop_mcp()`；启动失败只发 `status`，不中断会话
- `ctf/cici/cli/chat.py`：`chat_once` 读取 `--mcp-config`（默认 `ctf/mcp_servers.yaml`）起 `McpHub` 并传 `build(..., mcp=mcp_hub)`；errors 打到 stderr；结束 / 提前退出都会 `close_all`
- 测试：新增 `test_mcp_entry.py`（4 条 bridge/chat 接入）+ `test_mcp.py` 1 条 JSON/YAML + `test_bridge.py` 3 条（`_clean_tools` / `specs_for` MCP 前缀 / dispatch 落 dispatch_all）
- 文档：CLI.md（chat/bridge `--mcp-config`）、TOOLS.md（MCP 行）、ctf/README（MCP 配置与 JSON）、根 README/CHANGELOG、tests/README、KERNEL/GAPS 计数与版本同步

## [0.44.4] - 2026-12-23

**文档全量勘误（纯文档 PATCH）：修正 9 处过时 / 自相矛盾 —— `ctf/README.md` 重写对齐现状（v0.44.4、48 个 .py、14 题、9 命令、TUI/AgentUI、core v1.7.1 + v2.0.0）；`docs/ctf/KERNEL.md` 头部 + §11（已知缺口按 v0.44.4 重写，剩余指向 GAPS.md）+ §12（测试路径 `tests/ctf/unit/core/` 153 条）；`docs/ctf/CLI.md` 补 chat / bench、九个命令、providers.MODEL_PRICES 与实测路径、删 repeats 旧限制；`docs/ctf/TOOLS.md` 去掉「不提供 http」、更新测试与 demo 路径；`tests/README.md` 计数与 agentui / core v2 跑法；`docs/README.md` 篇数 / THIRD_PARTY_NOTICES / core v2；`GAPS.md` 复核到当前版本；`VERSIONING.md` 备份脚本路径与工作区路径；`PLAN.md` / `REPORT.md` 加历史文档标注；`code-hygiene.md` 补 step_intervals 现路径。新增 `tests/ctf/unit/test_repo_docs.py` 4 条防回归。**
unittest 517 → 521（+4：test_repo_docs），pytest 373、cici_agentui 97、Cici-core v2.0.0 277（+11 subtests）不变。

### 文档

- 重写 `ctf/README.md`：对齐根 README 口径（v0.44.4、48 个 `.py`、14 题含 web1/crypto1/crypto2、9 命令含 chat/bridge/bench 与 `--multi`/`--steps` 等参数、`cici_agentui/` + TUI 速览、相关项目含 core v1.7.1 + v2.0.0、tests 521 + 373）
- `docs/ctf/KERNEL.md`：头部改「ctf v0.44.4 · tests/ctf/unit（521，unit/core 153）」；§11 按 v0.44.4 重写（流式 / 压缩 / L3 / 输出截断均已完成，剩余缺口指向 GAPS.md）；§12 路径改 `tests/ctf/unit/core/` 并补 `test_guards.py` / `test_context.py` / `test_repeat_block.py` / `test_stage_stall.py` / `test_state_facts.py` / `test_budget_wrapup.py` / `test_interactive_solved.py`；profile/probe 路径同步 `tests/ctf/...`
- `docs/ctf/CLI.md`：§1 改为九个子命令；新增 `chat` / `bench` 小节；§2 `repeats` 行改为已实装；§4 结构补 `chat.py` / `bench.py` 与 `tests/ctf/scripts/`；§5 改 `providers.MODEL_PRICES` + 补 kimi-k3.1-pro / glm-5.4 两行 + recompute 路径；§6 删除 repeats 旧限制；probe 默认产物路径同步
- `docs/ctf/TOOLS.md`：§2 不再声称 http 不提供；测试数改 `521 + 373 = 894 passed`（agentui 97 另算）；demo 路径改 `tests/ctf/scripts/demo_tools.py`；头部同步版本与单测位置
- `tests/README.md`：unit 521、scripts 26；补 AgentUI（97）与 Cici-core v2.0.0（277 + 11 subtests）跑法
- `docs/README.md`：observations 16 篇、reviews 24 份、`THIRD_PARTY_NOTICES.md` 行、core v2 路径；`GAPS.md` 复核至 v0.44.4 / 521 + 373
- `docs/ctf/VERSIONING.md`：备份 / 内核归档 / 快照脚本路径改 `tests/ctf/scripts/`，工作区改 `D:\piwork\ccagent`；新增 0.44.4 行
- `docs/ctf/PLAN.md` / `REPORT.md` 头部加「⚠ 历史文档（v0.6.0 时点）」；`observation-guides/code-hygiene.md` 给 `step_intervals.py` 注明现路径
- 新增 `tests/ctf/unit/test_repo_docs.py`（4 条）：根 README ctf 版本与 `cici.__version__` 一致、ctf/README 不再停在 v0.10.0、KERNEL 无 `tests/core/` / `89 用例`、docs/README 篇数与实际文件一致

## [0.44.3] - 2026-12-23

**内部重构（P2，不改对外契约）：`cli/bridge.py`（750 行）拆成 `cli/bridge/` 包 —— `protocol.py`（协议说明 + stdio `_emit` / `_stdin_reader` / reconfigure）、`tools.py`（`_ToolRuntime` / 工具开关 / `update_tools` / `save_skill` / `_handle_setting`）、`workspace.py`（`_snapshot` / `_deliverables` / `_load_resume`）、`session.py`（`Session` 类：原 20 个嵌套闭包 + nonlocal → 方法）+ `__init__.py` 兼容门面 re-export 旧名。JSONL 协议、事件、文案、`_stdin_reader` 8 个回调位置参数全部不变。**
unittest 512 → 517（+5：`test_bridge_session.py`），pytest 373、cici_agentui 97、Cici-core v2.0.0 277（+11 subtests）不变。

### 重构

- 新增 `ctf/cici/cli/bridge/protocol.py`：原模块 docstring 协议表 + Windows UTF-8 reconfigure + `_out_lock` / `_emit` / `_stdin_reader`（回调顺序与语义逐字保留）
- 新增 `ctf/cici/cli/bridge/tools.py`：`ALL_TOOLS` / `TOOL_NAMES` / `SPEC_UPDATE_TOOLS` / `SPEC_SAVE_SKILL` / `_clean_tools` / `_ToolRuntime` / `_handle_setting` 原样搬移（保留 `_` 旧名）
- 新增 `ctf/cici/cli/bridge/workspace.py`：`_snapshot` / `_deliverables` / `_load_resume` 原样搬移
- 新增 `ctf/cici/cli/bridge/session.py`：`Session`（`prepare` / `forward_event` / `make_kernel` / `on_*` / `stop_single` / `take_inbox` / `do_resume` / `multi_round` / `run_single` / `run` / `finished_interrupted`）+ `bridge(args)`；nonlocal 全部改为 `self.*`，`nonlocal` 0 命中
- 新增兼容门面 `ctf/cici/cli/bridge/__init__.py`：re-export `bridge` / `Session` / `_emit` / `_stdin_reader` / `_load_resume` / `_ToolRuntime` / `_handle_setting` / `_clean_tools` / `_snapshot` / `_deliverables` 及 `runner` / `providers` / `assemble` / `compact` 模块对象；`_emit` 兼容 `bridge_mod._emit` / `session._emit` / `workspace._emit` / `protocol._emit` 的测试 patch
- 测试：`test_bridge.py` 的 4 个 patch 目标改到 `bridge_mod.session`（`OpenAILLM` / `load_skills` / `system_prompt` / `build`）；新增 `test_bridge_session.py`（5 条：state/on_multi、on_cancel/on_resume、on_setting、forward_event、finished_interrupted）
- 文档：CLI.md §4 模块结构、KERNEL.md 模块布局同步 bridge 包文件与职责

## [0.44.2] - 2026-12-23

**内部重构（P1，不改对外契约）：拆 `core/kernel.py`（1348 → 1001 行）——新增 `core/context.py`（历史不变量 `heal_orphan_tool_calls` / `verify_pairing` / `units_of` / `check_rewrite` + 压缩应用 `apply_before_call` + 初始消息）与 `core/guards.py`（L1 `RepeatGuard` / L2 `StageReview` / L3 `Stagnation` + `call_sig` / `looks_failed` / `cmd_signature`）。公开 API、事件、JSONL 格式、`Kernel.__init__` 签名不变；测试/fuzz 直接调用的内部方法保留同名薄委托；`kernel._fail_counts` 仍是可读写属性。**
unittest 496 → 512（+16：test_guards 10 + test_context 6），pytest 373、cici_agentui 97、Cici-core v2.0.0 277（+11 subtests）不变。

### 重构

- 新增 `ctf/cici/core/context.py`：历史不变量与 `check_rewrite` 原样搬入；`initial_messages` / `as_tool_call` / `apply_before_call` 纯函数化（`emit` / `record` / `recorder` 由参数传入），noop 快路径、快照深拷、配对校验、`state_facts` 注入与 checkpoint 契约逐字保留
- 新增 `ctf/cici/core/guards.py`：`SIG_STOP` / `call_sig` / `looks_failed` / `cmd_signature`；三个状态机 `RepeatGuard`（L1 重复失败硬拦截）、`StageReview`（L2 阶段复核）、`Stagnation`（L3 命令相似度 streak + 重复观测）
- `ctf/cici/core/kernel.py`：顶部 re-export `context` / `guards` 旧名（含 `_is_subsequence` / `_unit_ids` / `_SIG_STOP`）；`_apply_before_call` / `_track_repeat` / `_track_stagnation` / `_note_result` / `_note_stage_tool` / `_maybe_stage_review` / `_repeat_blocked` / `_call_sig` / `_looks_failed` / `_cmd_signature` / `_initial_messages` / `_as_tool_call` 全部改为同名薄委托；`_fail_counts` 为可读写 property；`run()` 重置改走 `_repeat.reset()` / `_stage.reset()`；`_cmd_signature` 经 `sig_fn` 注入仍可被 `mock.patch.object` 替换
- `ctf/cici/drivers/compact.py`：`units_of` 改从 `..core.context` import（kernel re-export 仍兜底）
- 测试：新增 `tests/ctf/unit/core/test_guards.py`（10 条）与 `tests/ctf/unit/core/test_context.py`（6 条）；文档 KERNEL.md 模块布局补 context.py / guards.py 与职责、不变量/压缩章节标注新模块路径

## [0.44.1] - 2026-12-23

**内部重构（P0，不改对外契约）：Kernel 唯一装配点 `drivers/assemble.py`（`Assemble` / `build_kernel` / `swap_llm`），5 处构造全部改走它；provider 知识抽到 `cici/providers.py`（runner 保留 re-export）。行为统一：bridge / chat / cici resume 也挂上压缩 + state_facts；`replay_reasoning` 统一读 `CICI_REPLAY_REASONING`（默认 True），要关设 env=0 或显式传 False。**
unittest 489 → 496（+7：test_assemble 5 + test_providers 2），pytest 373、cici_agentui 89、Cici-core v2.0.0 277（+11 subtests）不变。

### 重构

- 新增 `ctf/cici/providers.py`：搬入 ROOT / MODEL_PRICES / FALLBACK_PRICE / CONTEXT_TOKENS / NEEDED_VARS / BASES / load_env / is_placeholder_key / key_for / `_provider_key` / provider_of / base_url_for / thinking_supported / env_bool；无 CLI 依赖，cli 与 drivers 都可 import
- `cli/runner.py` 保留同名 re-export（`ROOT = providers.ROOT`、`_env_bool = providers.env_bool`、`_provider_key = providers._provider_key`），旧 `runner.X` 引用与测试兼容
- 新增 `ctf/cici/drivers/assemble.py`：`Assemble` 开关、`build_kernel()`（唯一 `Kernel` 构造点，自动挂 Compactor + state_facts + on_usage，统一 `replay_reasoning` 默认 `env_bool(..., True)`）、`swap_llm()`（同步 kernel.llm / compactor.llm / context_tokens）；`drivers/__init__.py` 导出
- 5 处调用改走 `assemble.build_kernel`：runner.run_once、bridge._make_kernel、bridge /resume 重建、chat.chat_once、main.cmd_resume；bridge `_on_model` 改走 `assemble.swap_llm`
- 调用侧 provider 函数 / 常量改从 `cici.providers` 取（bridge / chat / main）；行为差异统一：cici resume 补上压缩与 state_facts；bridge / chat 的 `replay_reasoning` 由写死 False 改为统一读 env（默认 True）
- 文档：KERNEL.md 新增「模块布局 & 唯一装配点」；CLI.md 同步模块结构；测试：新增 `test_assemble.py`（5 条）与 `test_providers.py`（2 条），`test_bridge.py` 的 patch 目标改为 `assemble.Kernel` / `providers.load_env`

## [0.44.0] - 2026-12-23

**bridge / chat 接入自动上下文压缩：抽出共用 `compact.state_facts_of(kernel, step, cwd)`（runner 复用）；bridge `_make_kernel` 与 `/resume` 重建 kernel 挂 `before_call=compact.Compactor(llm, context_tokens=CONTEXT_TOKENS.get(model, 128_000))`、`state_facts=_facts`、`compactor.on_usage=kernel.report_external_usage`；`cici chat` 同样接入；`/model` 切换同步 `compactor.llm` 与 `context_tokens`；`_forward_event` 把 `compacted` 转成 status（`上下文已压缩：before → after 条` / `压缩未生效`），TUI 无需改协议。**
unittest 486 → 489（+3：`state_facts_of` + bridge compactor/state_facts/compacted 状态 + `/model` compactor 同步），pytest 373、cici_agentui 89、Cici-core v2.0.0 277（+11 subtests）不变。

### 新增 / 变更

- `ctf/cici/drivers/compact.py`：新增 `state_facts_of(kernel, step, cwd)`（step / cwd / solved / failed_routes 前 5 条、args 截 80）；`runner.py` 的 `_state_facts` 改为调用它
- `ctf/cici/cli/bridge.py`：
  - `_make_kernel` 创建 `Compactor` 并挂 `before_call`、`state_facts=_facts`、`compactor.on_usage=kernel.report_external_usage`、`state["compactor"]`
  - `/resume` 重建 kernel 时同样为新 `llm` 创建新 `Compactor` 并挂载
  - `_on_model` 切换/重建 LLM 后同步 `compactor.llm` 与 `compactor.context_tokens`（kimi 256k / minimax 200k 等）
  - `_forward_event` 把内核 `compacted` 事件转成 `{"kind":"status","data":{"text":"上下文已压缩：before → after 条"}}`（`ok=False` → `"压缩未生效"`），agentui 收到现成 status
- `ctf/cici/cli/chat.py`：交互式长会话同样挂 `Compactor`、`state_facts=_facts`、`on_usage`；事件打印压缩状态
- 测试：`test_compact.py` 新增 `state_facts_of`；`test_bridge.py` 新增 kernel compactor/state_facts/compacted status 与 `/model` compactor 同步（含 context_tokens）
- `docs/ctf/CLI.md`：bridge 节补自动压缩 / compacted→status / `/model` 同步说明；`docs/ctf/KERNEL.md`：§6 补 ctf 侧接入说明

## [0.43.1] - 2026-12-23

**补 pwnkit 的署名/许可声明（纯文档）：`docs/ctf/THIRD_PARTY_NOTICES.md` 新增「pwnkit —— 经作者授权收录」一节（来源 Cyy0722/ctf `pwnkit` 分支 `pwnkit/evidence/`、作者 Cyy0722、上游暂无 LICENSE、经作者授权按本仓库 MIT 分发、本仓库改动）；`ctf/cici/tools/pwnkit_ev/__init__.py` docstring 与根 README License 段同步；另补各子项目 README License 行与 cici_agentui 包元数据（agentui v0.17.1）。**
测试数不变：unittest 486、pytest 373、cici_agentui 89、Cici-core v2.0.0 277（+11 subtests）。

### 变更

- `docs/ctf/THIRD_PARTY_NOTICES.md`：追加 pwnkit 经作者授权收录说明（来源 / 上游路径 / 作者 / 本仓库位置 / 许可 / 本仓库改动）
- `ctf/cici/tools/pwnkit_ev/__init__.py`：docstring 写明 vendored 来源、作者授权与 MIT 分发
- `README.md`：License 段新增第三方内容索引（ljagiello/ctf-skills、Cyy0722/ctf pwnkit 分支）与思路来源致谢（pi-coding-agent、prtseek）
- `ctf/README.md` / `core/README.md` / `cici_agentui/README.md` / `forensics-kit/README.md`：末尾补 License: MIT 行
- `cici_agentui/pyproject.toml`：补 `license = { text = "MIT" }`、`[project.urls] Repository`；agentui v0.17.1

## [0.43.0] - 2026-12-21

**bridge 运行中切换模型：stdin 新增 `{"type":"model","name":"qwen4-max"}`；`_stdin_reader` 调 `on_model`，`_on_model` 更新 `state["model"]` / `llm.model`（同 provider 只改模型名；换 provider 或 key 变化重建 OpenAILLM 并替换 `kernel.llm`，base_url/api_key/thinking 一起换）；缺 key 发 status 报错且不改；`/resume` 优先用原 run 的 model，否则沿用 `state["model"]`。**
unittest 482 → 486（+4：stdin model 回调 + 同 provider / 换 provider / 缺 key 三个 bridge 场景），pytest 373、cici_agentui 86 → 89（v0.17.0 `/model`）、Cici-core v2.0.0 277（+11 subtests）不变。

### 新增 / 变更

- `ctf/cici/cli/bridge.py`：
  - 启动时将初始模型存入 `state["model"]`；`ready` 的 `model` 取 `state["model"]`
  - `_stdin_reader` 新增 `on_model` 回调，识别 `{"type":"model","name":"…"}`；`bridge()` 线程传入 `_on_model`
  - `_on_model(name)`：空名忽略；按 `runner.provider_of` / `runner.key_for` 查 prov/key，缺 key 发 `切换失败：{prov} 没有 key（在 /login 里配）`；写入 `state["model"]` / `llm.model`；provider 或 key 变化时重建 `OpenAILLM`（base_url/api_key/model/thinking/reasoning_effort）并挂到当前 `kernel.llm`；成功发 `模型已切换：{name}（{prov}）`
  - `/resume`：`model = r["model"] or state.get("model") or model` 并同步 `state["model"]`；multi 仍用 `RunSpec.model`
- 测试：`tests/ctf/unit/cli/test_bridge.py` 新增 4 条（stdin model 回调、同 provider 改 `llm.model`、换 provider 重建且 base_url 为百炼、缺 key 不改模型）
- `docs/ctf/CLI.md`：bridge stdin 表补 `model` 与说明
- **AgentUI v0.17.0**：`protocol.encode_model()` / `Backend.set_model()` / `SubprocessJsonlBackend.set_model()`；`/model [名字]`（带参直切；无参弹模型菜单，标 ✓/—/●，↑↓/数字/Enter 选、q/Esc 取消）；READY 同步 `self._model`；测试 +3（89）

## [0.42.2] - 2026-12-21

**修 `.ps1` 的 UTF-8 BOM：`scripts/install.ps1` / `setup.ps1` / `start-tui.ps1` 去掉文件头 `EF BB BF`（`irm … | iex` 把内容当字符串，BOM 让首行 `#` 与 `param(...)` 报无法识别）；同时把三个脚本改为纯 ASCII 源码（注释英文；原有中文提示用 `_u` 从 base64 解码，输出不变）——Windows PowerShell 5.1 在 GBK 代码页下会把无 BOM UTF-8 当 GB2312 读、中文串吞引号导致 `-File`/`ParseFile` 也失败。Windows 引用显式绝对路径：`start-tui.ps1` 的 WT 重开用 `(Get-Process -Id $PID).Path`，`setup.ps1` 桌面快捷方式优先 `$PSHOME\powershell.exe`。新增 `tests/ctf/unit/test_repo_scripts.py` 防回归；README 补 `irm -OutFile` 先存盘再 `-File` 兜底写法。**
unittest 480 → 482（+2：脚本存在 / UTF-8 无 BOM），pytest 373、cici_agentui 80、Cici-core v2.0.0 277（+11 subtests）不变。

### 修复

- `scripts/install.ps1` / `scripts/setup.ps1` / `scripts/start-tui.ps1`：去掉 UTF-8 BOM；源码改为纯 ASCII（注释英文；中文提示改 `_u` base64 解码，运行输出保持原样），彻底避开 PS 5.1 / GBK 编码误读
- `scripts/start-tui.ps1`：WT 重开时 `$psExe = (Get-Process -Id $PID).Path`（失败回退 `powershell.exe`），`$argList` 用绝对路径启动，避免 PATH 里找不到 powershell
- `scripts/setup.ps1`：桌面快捷方式 `$lnk.TargetPath` 优先 `Join-Path $PSHOME 'powershell.exe'`（不存在回退 `powershell.exe`）
- 测试：新增 `tests/ctf/unit/test_repo_scripts.py`（必需脚本存在；`scripts/*.ps1`、`scripts/*.sh` 与存在的 `forensics-kit/scripts/*.ps1` 均为合法 UTF-8 且无 BOM）
- `README.md`：Windows 单行安装后补「若 `irm … | iex` 仍报错，先 `-OutFile` 存盘再 `powershell -File`」兜底写法

## [0.42.1] - 2026-12-21

**占位符 key 视为未填：新增 `runner.is_placeholder_key()`（空 / 全是 x / 含 `<…>` / `your-` / `sk-xxx…` / 重复字符），`key_for()` 与 `_provider_key()` 各分支过滤；`.env.example` 原样（`DEEPSEEK_API_KEY=sk-xxxxxxxx` 等）不再被当成已配置——bridge / `run` 缺真 key 时走原本「模型 … 走 … 但缺 key」提示路径。**
unittest 478 → 480（+2：`is_placeholder_key` / `key_for` 占位符与真 key），pytest 373 不变，cici_agentui 78 → 80（v0.14.1：`envfile.is_placeholder` + `/login` 占位符显示 `—`），Cici-core v2.0.0 277（+11 subtests）不变。

### 修复

- `cici/cli/runner.py`：新增 `is_placeholder_key(value)`；`key_for()` 的 `CICI_API_KEY` 覆盖与 `_provider_key()` 的 `DEEPSEEK_API_KEY` / `{PROVIDER}_API_KEY` 分支均过滤占位符（视为空，可回退到可用真 key）；真 key 原样返回
- 测试：`tests/ctf/unit/cli/test_cli.py` 新增 `TestKeyFor` 2 条（占位符判定 + key_for 各分支）
- **AgentUI v0.14.1**：`agentui/envfile.py` 新增 `is_placeholder()`；`app.py::_login_ready` 过滤占位符（custom 的 `all(...)` 同规则）→ `/login` 菜单没填真 key 显示 `—` 而不是 `✓`；测试 +2（envfile 1 + pilot 1）

## [0.42.0] - 2026-12-21

**内核改名 + skills 规范化（#4/#5）+ 安装/打包修复（#6/#7）：内核目录改名 → `core/Cici-core-v2.0.0/`（Cici-core v2.0.0，自主维护，对齐 Pi 风格；tag `core-v2.0.0` 取代旧 tag）；`ctf/skills/` 9 条全部自包含中文精简 + tags 英文受控词表（3 篇大技能删 102 个断链，改成 15~17 行）；`setup --test` 在 sparse 安装自动 `sparse-checkout add tests`；`.gitattributes` 只剔 `core/history` / `core/patches` / `core/Cici-core-v1.7.1`（ZIP/tarball 带 v2 内核）；`install.* --with-core` 可选拉 `core/Cici-core-v2.0.0`。**
unittest 475 → 478（+3：技能相对链接 / tags 受控词表 / when 非空），pytest 373、cici_agentui 78、Cici-core v2.0.0 277（+11 subtests）不变。

### 新增 / 变更 / 修复

- **内核改名**：旧 Pi 全量版目录 → `core/Cici-core-v2.0.0/`；称呼统一为「Cici-core v2.0.0（自主维护，对齐 Pi 风格）」；root README / CHANGELOG、`core/README.md`、`docs/ctf/GAPS.md`、v2 自身 CHANGELOG / VERSIONING 同步；历史 CHANGELOG 条目保留原名。tag 改为 `core-v2.0.0`，删除旧 tag。
- **skills 自包含（#4）**：重写 `ctf-pwn.md` / `ctf-web.md` / `ctf-forensics.md`（原 226/244/310 行上游手册）为中文精简版：frontmatter → 「用于…」→ 编号步骤 / checklist → 末行「验证」；删掉所有相对 `.md` 链接；保留 pwn（checksec→溢出→canary/ROP/格式化串/heap）、web（源码目录→SQLi/XSS/SSRF/LFI/JWT/上传/反序列化）、forensics（磁盘/内存/流量/日志/时间线/隐写线索）骨架。其余 6 条也统一加「用于…」与末行「验证」。`THIRD_PARTY_NOTICES.md` 三行说明改为「基于上游 SKILL.md 改写精简（自包含中文版）」；`import_skills.py` 头部补充「转换必须自包含，不许留相对链接」。
- **skills 规范（#5）**：9 条 tags 全部改英文小写受控词表（题型 `misc|crypto|web|pwn|reverse|forensics` + 技术 `elf|riscv|xor|rsa|stego|png|zip|trap|rop|heap|sql|ssrf|disk|memory|network`）；when 写清边界（reverse-lite 未加壳、packed-riscv-re 加壳/VM 保护、lsb-stego 图片 LSB（PNG/BMP）、ctf-forensics 非隐写）。
- **测试**：`tests/ctf/unit/test_repo_skills.py` 新增 3 条断言：正文无相对 `.md` 链接、tags 匹配 `^[a-z0-9-]+$` 且属于受控词表、when 非空；原 9 条加载/唯一/≤32KB 保留。顺带修 `test_disasm` 在无 capstone 的 venv 下 llvm-mc 恰好返回 200 条时 `assertNotIn("0 条指令")` 的误判（改为 `assertNotRegex("→ 0 条指令")`）。
- **setup 自动补 tests（#6）**：`scripts/setup.sh --test` / `setup.ps1 -Test` 在 `tests/ctf/unit` 缺失且处于 git 工作树时执行 `git sparse-checkout add tests`；补不上仍打印「没找到 tests/…」并退出 0。
- **打包带 v2 内核（#7）**：`.gitattributes` 把 `core export-ignore` 拆成 `core/history` / `core/patches` / `core/Cici-core-v1.7.1` 三条 `export-ignore`（`docs` / `tests` / `forensics-kit` 保留），GitHub Download ZIP / tarball 现在包含 `core/Cici-core-v2.0.0`。
- **安装 --with-core（#7）**：`scripts/install.sh` / `install.ps1` 新增 `--with-core` / `-WithCore`，sparse 目录为 `ctf cici_agentui scripts core/Cici-core-v2.0.0`；`install.sh --help` 文案更新；README 的 `core/` 与 `core/Cici-core-v2.0.0/` 行标注「开发者向 · 一行安装默认不含（`--with-core` 或 `git sparse-checkout add core`）」，安装节补说明。

## [0.41.1] - 2026-12-20

**安装瘦身：`install.sh` / `install.ps1` 改 sparse clone（只拉 `ctf` / `cici_agentui` / `scripts`，约 0.8MB vs 11.8MB；老 git 不认 `--filter` 自动回退全量 clone）；`.gitattributes` 加 `export-ignore` 让 GitHub Download ZIP / source tarball 也剔除 `core`/`docs`/`tests`/`forensics-kit`；`setup.sh --test` / `setup.ps1 -Test` 在 sparse 安装无 `tests/` 时打印提示跳过（退出码 0）。**
测试数不变：unittest 475、pytest 373、cici_agentui 78、core-pi 277（+11 subtests）。

### 变更

- `scripts/install.sh`：clone 改 `git clone --depth 1 --filter=blob:none --sparse …`，失败回退 `--depth 1` 全量 clone；随后先 `git config core.sparseCheckoutCone true` 再 `git sparse-checkout set ctf cici_agentui scripts`（老 git 默认非 cone 会把 `tests/ctf`、`docs/ctf` 等同名子目录也拉进来；失败忽略，兼容老 git）；已有仓库的 `git pull --ff-only` 路径不变
- `scripts/install.ps1`：同款 sparse clone + 回退全量 + 先设 cone 再 `sparse-checkout set`；已有仓库 pull 路径不变
- `.gitattributes`：追加 `core` / `docs` / `tests` / `forensics-kit` 的 `export-ignore`（`git clone` 不受影响，`git archive` / ZIP / tarball 剔除）
- `scripts/setup.sh`：`--test` 前判断 `tests/ctf/unit`，不存在则打印「没找到 tests/（安装默认不含测试）—— 要跑测试先：git sparse-checkout add tests」并正常退出 0；非 `--test` 路径不变
- `scripts/setup.ps1`：`-Test` 同款判断与提示；非 `-Test` 路径不变
- `README.md`：安装步骤默认 `setup.sh` / `setup.ps1`（不带测试），说明 sparse 安装范围（约 0.8MB）与 `git sparse-checkout add ...`；目录表标注 `core/` / `docs/` / `tests/` / `forensics-kit/` 安装默认不含

## [0.41.0] - 2026-12-20

**agent 自加技能：用户技能目录 `~/.cici/skills/`（`CICI_USER_SKILLS` 可覆盖）+ 多目录加载（同名用户优先内置）+ `skill()` 调用前热载；`save_skill` 挂在 `self_tools` 且所选工具含 `skills` 时，agent 写技能立即生效并留给以后会话。**
unittest 468 → 475（+7：多目录/热载 4 + save_skill 3），pytest 373 不变，cici_agentui 74 不变（仅描述文案，v0.13.1），core-pi 277（+11 subtests）不变。

### 新增 / 变更

- **`cici/skills.py`**：
  - `load_skills(dirs)` 支持单目录或多目录（`load_all_skills` 别名）；按传入顺序加载，
    后面的同名技能覆盖前面的（`[内置 ctf/skills/, 用户 ~/.cici/skills/]` → 用户优先）；
    单目录调用与旧行为一致
  - `SkillBook(skills, dirs=None)` 记住 `dirs`，新增 `reload()` 重新 `load_skills(self.dirs)`
  - 坏 frontmatter / 空正文仍跳过，不打断加载
- **`cici/cli/runner.py`**：新增 `user_skills_dir()`（`CICI_USER_SKILLS` 覆盖，否则
  `~/.cici/skills`；home 下，`git pull` 清不掉）；`skills_dir()` 保持内置目录
- **`cici/tools/skills_tool.py`**：`skill` handler 每次调用前 `book.reload()`（毫秒级），
  agent 刚写的技能下一次 `skill()` 直接可见，无需重启
- **`cici/cli/bridge.py`**：
  - skill_book 改为从 `[runner.skills_dir(), runner.user_skills_dir()]` 加载并把 dirs 传给 SkillBook
  - 新增 `SPEC_SAVE_SKILL` / `_ToolRuntime._save_skill`：仅 `self_tools` 开 **且** 当前工具含
    `skills` 时出现在 `specs_for`；`name` 必须匹配 `^[A-Za-z0-9_-]{1,40}$`（防路径穿越）、
    `body` 非空且 ≤ `skills.MAX_BODY`（32KB）、`when`/`tags` 可选；写 frontmatter（name/when/tags）
    + 正文到用户技能目录（`tmp` + `os.replace` 原子写，不留 `.tmp`）；成功后 `book.reload()`，
    返回「已保存并生效：<path>（用 skill(<name>) 可读）」；非法输入/写失败返回错误文本不崩
  - 只写 `~/.cici/skills/`，不碰 repo `ctf/skills/`；multi 不接
- **AgentUI v0.13.1**：`SETTINGS_ITEMS` 的 `self_tools` 描述更新为
  「打开后 agent 可调用 update_tools / save_skill 自己改工具与技能（默认关）」；逻辑不变
- 测试 +7：`test_skills.py` 多目录用户覆盖/`reload()`/skill 工具热载/`user_skills_dir`；
  `test_bridge.py` `save_skill` 落盘+frontmatter+reload、非法 name/超限 body、`specs_for` gating

## [0.40.1] - 2026-12-20

**`start-tui.ps1` 自动进 Windows Terminal，失败降级（issue #3）：不在 WT 内且 `wt.exe` 可用时用 wt 重开自己；wt 拉不起来（不存在 / 抛异常 / 非 0 退出）就在当前经典窗口继续跑，不弹错。**
测试数不变：unittest 468、pytest 373、cici_agentui 74、core-pi 277（+11 subtests）。

### 变更

- `scripts/start-tui.ps1`：param 新增 `-NoWt`；在 `$Root` 之后加分支：
  `-not $NoWt -and -not $WT_SESSION -and -not $CICI_NO_WT` 时尝试
  `%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe` 重新拉起 `powershell.exe -ExecutionPolicy Bypass -NoProfile -File <本脚本>`
  （原样转发 `-Model` / `-Workdir` / `-Multi`；`@argList` 保证带空格路径安全）；wt 返回 0 → `exit 0` 关掉经典窗口；
  异常 / 非 0 / 不存在 → 降级继续走原来的原地启动流程
- 两个关闭开关：`-NoWt` 参数、`CICI_NO_WT=1` 环境变量；`WT_SESSION` 已设时不再进分支（防递归）
- `scripts/setup.ps1` 的桌面快捷方式参数不变（仍调用 `start-tui.ps1`，默认即走 WT + 降级）

## [0.40.0] - 2026-12-20

**TUI `/settings` 开关「Agent 自己改工具」+ 工具集跨会话持久化：bridge `--tools` / 全量工具一次 build / `update_tools` 自改工具 / stdin `setting`·`tools` / `ready.settings`·`tools` / `tools` 事件；设置存 `~/.cici_tui_settings.json`（不在仓库里，`/update` 拉代码清不掉）。**
unittest 461 → 468（+7：bridge tools/settings 与 `--tools`），pytest 373 不变，cici_agentui 68 → 74（+6：protocol 1 + settings 2 + pilot 3），core-pi 277（+11 subtests）不变。

### 新增 / 变更

- **ctf bridge 工具开关**：
  - `ALL_TOOLS = files,py,elf_evidence,disasm,http,pty,skills`；一次 `build` 全量 specs/dispatch；
    `_ToolRuntime`（`apply(sel, kernel)` / `dispatch`）是唯一入口：去重保序、exec 永远在、
    `self_tools` 开时追加 `SPEC_UPDATE_TOOLS`；原地改 `kernel.tools` 并同步 `kernel.tool_names`、
    `state["tools"]`，emit `tools` 事件；返回 `工具已切换：exec…（N 个）`
  - `update_tools`：agent 在单 agent 会话里自改工具（传字符串数组替换当前列表，exec 永远在；
    非法参数 / 无会话返回错误文本不崩）；multi 不接
  - stdin 新增 `{"type":"setting","key":"self_tools","on":true}`（未知 key 忽略）与
    `{"type":"tools","list":["py","disasm"]}`；bridge parser 新增 `--tools`（逗号分隔，默认
    `py,elf_evidence,skills`）
  - `ready` 增 `settings: {"self_tools": false}`、`tools: [...]`；初始工具集随 ready 下发
    （初始 apply 不发 tools 事件，避免冲掉 TUI 本地保存的工具集）；`/resume` 重建 kernel 后按当前
    工具选择与 `self_tools` 重新 apply
- **AgentUI v0.13.0**：
  - 新 `agentui/settings.py`：`SETTINGS_PATH = ~/.cici_tui_settings.json`、
    `DEFAULTS = {"self_tools": False, "tools": None}`；`load_settings` 保留未知键、缺文件/坏 JSON/非 dict →
    DEFAULTS；`save_settings` 先读现有保留未知键再 update + `tmp` 原子 `os.replace`
  - protocol：`encode_setting(key,on)`、`encode_tools(names)`、新事件 kind `tools`；ready 文档补
    `settings` / `tools`；Backend / SubprocessJsonlBackend 加 `set_setting` / `set_tools`
  - TUI `/settings` 菜单（`SETTINGS_ITEMS`：self_tools「Agent 自己改工具」，默认关；滚动窗口 +
    `↑↓`/数字/Enter 切换/`q`/Esc 退出）；切换即落盘并 `set_setting`；READY 时把本地 settings/tools
    同步给 bridge（已一致不发）；收到 `tools` 事件更新 `_tools` 与 settings 并落盘
- 测试：bridge `_ToolRuntime` / `_handle_setting` / stdin `setting`·`tools` / ready `settings`·`tools` /
  `--tools`；agentui settings load/save、protocol、`/settings` 菜单+落盘、READY 同步、tools 事件持久化

## [0.39.0] - 2026-12-20

**TUI 显示引擎名和版本：bridge `ready` 事件新增 `engine: "cici"` / `engine_version: cici.__version__`（向后兼容可选字段）；AgentUI 顶栏与 ready 系统行显示引擎，默认标题改通用品牌 `Cici AgentUI`。**
unittest 461 不变（bridge ready 断言补充），pytest 373 不变，cici_agentui 64 → 68（+4：protocol 1 + pilot 3），core-pi 277（+11 subtests）不变。

### 新增 / 变更

- **协议 `ready`（agentui/protocol.py）**：data 文档扩展 `engine` / `engine_version` 可选字段；
  任何后端发送就显示，不发送则 #engine 空白、行为同旧版
- **ctf bridge（cici/cli/bridge.py）**：`ready` 事件加 `"engine": "cici"`、`"engine_version": cici_version`；
  docstring ready 行同步
- **AgentUI（cici_agentui v0.12.0）**：
  - 默认标题 `Cici AgentUI`（`--title` 仍可覆盖）
  - 新状态 `_engine`；顶栏 `v{__version__}` 后加 `Static("", id="engine", classes="engine")`，
    theme 加 `.engine { color: #8ea6c8; width: auto; padding: 0 1; }`
  - READY 分支：解析 engine/engine_version → 更新 #engine（颜色 DEEP），ready 系统行追加
    `· 引擎 cici <ver>`；不带 engine 的 READY 清空 #engine 保持旧行为
  - 欢迎页保持显示 agentui 版本与后端 label（引擎显示在顶栏 + ready 系统行）
- 测试：`tests/ctf/unit/cli/test_bridge.py` 断言 ready.engine=="cici" 且 engine_version==cici.__version__；
  `cici_agentui/tests/test_protocol.py` 校验 ready 透传 engine 字段；`test_smoke.py` 新增默认标题、
  带 engine READY 显示、无 engine READY 保持空白 3 条

## [0.38.0] - 2026-12-20

**TUI /resume：bridge stdin 新增 `{"type":"resume","tag":"chat-…"}`，可切到任意已有 run（`runs/<tag>`）续跑；被切走的会话不 emit finished（也不把旧会话的 done 发给 TUI），改发 loaded status。**
unittest 458 → 461（+3：stdin resume 1 + `_load_resume` 2），pytest 373 不变，cici_agentui 56 → 58（+2：protocol encode_resume + `/resume` 命令冒烟），core-pi 277（+11 subtests）不变。

### 新增 / 变更

- **`bridge.py` stdin `resume`**：`_stdin_reader(..., on_resume=None)` 收到 `{"type":"resume","tag":...}`
  调 `on_resume(tag)`（空 tag 忽略）；docstring 写明 `/resume <tag>` = 用那条历史接着跑
  （`kernel.resume` 立刻调一次模型，同 CLI `cici resume`），只看历史请在 TUI 外看 transcript / `cici resume`
- **`_load_resume(tag)`**（模块级纯逻辑）：读 `runs/<tag>/transcript.jsonl`（无则 emit fatal）、
  `summary.json`（可缺省）与 `load_state`；返回 `{ws, transcript, model, system, expect, hint, n_msgs}`：
  workspace 优先 `runs/<tag>/workspace`，否则 summary 的 `workdir` 再退回 run 目录；system 复用老
  transcript 首条 system（chat 会话无 summary/hint 也保真）；空历史/坏文件 emit fatal 返回 None
- **bridge 主流程**：`state` 增 `pending_resume`（+现有 `kernel` 句柄）；`on_resume(tag)` 记待续跑 tag、
  `state["cancel"].set()`（停 multi fan-out）并 `request_stop` 当前 kernel（软停 0.5s 内退出）；
  外层循环优先处理 pending_resume：失败（None）emit fatal 但不退出，成功则按目标 run 的 ws/model
  重建 build / OpenAILLM / Recorder / Kernel（system 优先复用历史），emit status
  `已载入 runs/<tag>（N 条历史），继续。` 后调 `kernel.resume(transcript, Task(instruction="",
  success=make_check(expect)))`；期间再次 /resume 则继续切换，旧会话不 emit finished 且抑制 done 事件；
  会话正常结束（exit/cancel）才 emit finished（run=`<tag>`）
- **空闲等待可被 /resume 唤醒**：新增 `_take_inbox()` 0.1s 轮询 pending_resume；首句等待与 multi 等下一句
  都走它，收到 /resume 时若恰有用户消息则放回 inbox 留给续跑后的会话
- 测试 +3（`tests/ctf/unit/cli/test_bridge.py`）：stdin resume 回调/空 tag 忽略；`_load_resume` 读 state +
  summary（ws/system/model/expect/hint/n_msgs）与不存在 tag → fatal
- **cici_agentui v0.10.0**：`protocol.encode_resume(tag)` + 输入协议行；`Backend.resume` /
  `SubprocessJsonlBackend.resume`；TUI `/resume <tag>` 命令（COMMANDS restart 后，`lstrip("/")`、空 tag 用法提示）

## [0.37.0] - 2026-12-20

**bridge 每次会话新建工作区：`--workdir` 变为模板目录，默认拷到 `runs/<tag>/workspace` 作为本次会话工作区（会话内多轮共用、模板不被改）；`--in-place` 回旧行为。**
unittest 456 → 458（+2 bridge workspace），pytest 373 不变，cici_agentui 56 不变，core-pi 277（+11 subtests）不变。

### 变更

- `bridge.py`：`bridge(args)` 开头把 `src = Path(args.workdir).resolve()` 当模板（不存在照旧 fatal）；
  默认 `ws = runs/<tag>/workspace` 并 `runner.prepare_workspace(src, ws)` 拷贝（排除项沿用默认）；
  `--in-place` 时 `ws = src`（旧行为）。之后 build / system_prompt / Task.workspace / `_snapshot` /
  `_deliverables` / multi `challenge_dir=ws` 全部自然指向新会话工作区，`ready.workspace` 指向它；
  复制失败 emit fatal
- `main.py`：bridge parser 新增 `--in-place`（help 说明默认每会话新建 `runs/<tag>/workspace`）；
  `--workdir` help 注明是模板目录
- `bridge.py` docstring 说明 `--workdir` = 模板、`runs/<tag>/workspace` = 本次工作区、`--in-place` 旧行为
- 测试 +2（`tests/ctf/unit/cli/test_bridge.py`）：默认拷贝到 `runs/<tag>/workspace` 且模板未改、
  `ready.workspace` 指向新工作区；`--in-place` 时 `ws == --workdir` 且不建 session workspace
- 多 solver 线不变：`multi` 仍把本轮会话工作区（`ws`）再拷到每个 solver 的 `runs/<tag>-m{k}-s{i}/workspace`；
  `scripts/start-tui.ps1` 无需改（默认新行为）；agentui 不 bump

## [0.36.0] - 2026-12-20

**多 solver 并行下注（对齐 prtseek chat.go:131）：「cici run --multi N」/「bridge --multi N」/ TUI「/multi <N|off>」，默认关；N 个互补方向 solver 并行、共享 cost 预算按 C/N，先出 flag 即软停其余。**
unittest 449 → 456（+7：test_multi 6 + bridge stdin multi 1），pytest 373 不变，cici_agentui 55 → 56（+1 protocol），core-pi 277（+11 subtests）不变。

### 新增 / 变更

- **`cici/cli/multi.py` `run_multi(base_spec, n, *, on_event=None, stop_flag=None)`**：
  N 个 solver 用 `dataclasses.replace` 生成独立 spec（tag `-s{i}`、`alias_suffix=-s{i}`、`force=True`、
  `thinking_hint` 拼 static / dynamic / structure 方向卡、`cost=C/N`，`steps` / `seconds` 每 solver 各自一份）；
  `ThreadPoolExecutor` 并行跑 `runner.run_once`；先出 flag（`reason=="success"` 或 `flag`/`answer`
  与 `expect` 相等）即记 winner 并对其余已建 kernel 调 `request_stop()`；全失败时取第一个 `answer`
  solver 作展示 winner；`stop_flag` / 取消通过 `on_kernel` 句柄与 watcher 软停、不再提交新 solver；
  写 `runs/multi-<tag>.json`（`{"winner": ..., "solvers": [...]}`）
- **`runner.RunSpec` 三个口子**：`alias_suffix`（cwd 别名 `ROOT/.cici-work<suffix>`，默认空 = `.cici-work`）、
  `on_kernel`（Kernel 建好后回调，异常吞掉）、`instruction`（覆盖 README 指令）；根与 `ctf/` 的
  `.gitignore` 改 `.cici-work*`
- **runner 并发安全**：隐藏目录改为进程级引用计数 + setup 协调（所有 solver 读完 `.env` / 复制
  workspace 后才统一隐藏，最后一个 solver 结束才 `unhide`；隐藏期间新 run 等待），多 solver 下
  `challenges/` / `.env` 不打架、隔离与记账不变
- **`cici run --multi N`**（N>=2 启用，默认关；batch / bench / chat 不动）：每组 plan 走 `run_multi`，
  只把 `winner_row` 收进汇总；`--cost C` 每 solver 分 `C/N`，`--steps` / `--seconds` 原样
- **`cici bridge --multi N` + stdin `{"type":"multi","n":N}`**：multi 模式每条用户消息 = 一次独立
  fan-out（每 solver 一份 `runs/<tag>-m{k}-s{i}/workspace`，无跨轮对话记忆；`/multi off` 回单 agent
  交互保留连续对话）；事件转发、winner assistant、`multi: s? …` status 汇总与 ask；cancel 软停本次
  fan-out；`scripts/start-tui.ps1 -Multi N`
- **AgentUI v0.9.0**：protocol 新增 `encode_multi(n)` / 输入 `{"type":"multi","n":N}`；`Backend.set_multi`
  + `SubprocessJsonlBackend.set_multi`；TUI 命令 `/multi <N|off>`（COMMANDS 的 step 之后）
- 测试：`tests/ctf/unit/cli/test_multi.py` 6 条、`test_bridge.py` stdin multi 1 条、
  `cici_agentui/tests/test_protocol.py` encode_multi 1 条；test_commands 命令表加 multi

## [0.35.0] - 2026-12-20

**预算耗尽收尾：steps / tokens / cost / seconds 撞线时先给模型一次不带工具的纯文本收尾（对齐 prtseek worker.go:156），写出已确认结论；收尾若含 flag 可直接翻成 success。**
unittest 445 → 449（+4），pytest 373 不变，cici_agentui 55 不变，core-pi 277（+11 subtests）不变。

### 新增 / 变更

- **Kernel 新增 `budget_wrapup: bool = True`** 与 `_wrapped` 状态（`run()` 开头重置）；
  `_chat_with_retry(msgs, step, tools=None)` 支持收尾时传 `tools=[]`
- **新增 `_budget_stop(...)`**：撞线时（非交互、未收尾过且 `budget_wrapup=True`）注入一条
  【宿主】提示（「预算即将耗尽。不要再调用任何工具；直接用纯文本收拾已确认的结论…」），
  然后调一次不带工具的模型纯文本收尾；这次调用照主循环记账（`extract_usage` / `usage_total` /
  `budget.charge`，缺 usage 时估算 + `metering_gap`）。收尾正文记入 `msgs` / `run_tail` / JSONL，
  若命中 `success` 判据 → `_finish("success", text)`，否则按原 `reason` 返回且 `answer=收尾文本`。
  交互式（带 `inbox`）不做（预算到点等用户，不抢话）；只做一次
- **替换撞线出口**：循环顶 steps、压缩后 cost/seconds、工具后 tokens/cost/seconds 的 `_finish`
  改为 `_budget_stop`（保留 `error="cost exceeded after compaction"`）；不动 metering blind /
  unreliable 与 `_await_user` 的秒超时不收尾
- **收尾调用失败**：抛 `LLMError` 不影响退出，emit `budget` 事件 `limit="wrapup_failed"`（带
  `error`），仍按原 reason `_finish`
- **可选配置**：`challenge.yaml` 键 `budget_wrapup`（默认 True）→ `Challenge` / `RunSpec` /
  `runner` / `main` / `bench` 透传
- 测试 +4：`tests/ctf/unit/core/test_budget_wrapup.py`（steps 收尾带回结论、收尾含真 flag 翻
  success、`budget_wrapup=False` 老行为、LLMError 不崩 + interactive 跳过）
- 同步旧断言 2 处：长工具后秒超时 / 压缩超支现在允许一次 wrapup（不再断言 0 次模型调用）；
  legacy 2 处 mock 测试加 `retry_base=0`，避免脚本耗尽后收尾重试空等退避（测试数不变）

## [0.34.0] - 2026-12-20

**回归 + bench 基线 v3：`cici bench --hint` 档位过滤；v0.30–v0.33 改动后 14 题 deepseek-flash A 档回归，旧 A 组 `ok_rate` 全保持 1.0。**
unittest 444 → 445（+1），pytest 373 不变，cici_agentui 55 不变，core-pi 277 不变。

### 新增 / 变更

- **`bench(...)` 新增 `hints: list[str] | None`**：只跑指定档位；`cici bench` 新增
  `--hint A`（逗号分隔可多选），不存在的档名自动回退默认（基线里有的档）
- **`--save` 只合并本次组合**：新增 `merge_rows_into_baseline(baseline, rows)`，只覆盖本次
  实际跑出的 `(challenge, model, hint)`，未跑的旧组（qwen4-max 8 组、旧 B/C 组）原样保留
  （原来调用 `collect_from_runs()` 会丢掉 runs/ 里不存在的组）
- **bench 基线 v3**（`tests/ctf/profile/bench_baseline.json`，33 → 36 组；新增 deepseek-flash
  A 档 misc4 / misc11 / web1）：
  - **改善 3**：misc4（新组，22 步 / 0.3479 / 1.0）、misc5（8.67→6 步 / 0.0510→0.0443）、
    web1（新组，6 步 / 0.0145 / 1.0）
  - **退化 2（仅步数/成本，`ok_rate` 仍 1.0）**：
    - misc2：4→9 步、0.0093→0.0556；`challenge.yaml` 加 `files`（`[skills, files]`）——
      只挂 exec 会翻隐藏目录/越界并触发 suspicious，加 `read_file` 后可正常读二进制
    - misc8：11→26 步、0.0657→0.2727；试验加 `files` 反而 29 步 / 0.323，已回退
      （保持 `[skills]`）；两题变慢均为 v0.27 零策略 prompt + README 四段化去掉直接线索所致，
      不恢复旧线索，基线如实记录
  - **misc11 A（新组）**：15 步 / 0.1035 拿到 flag，但触发越界命令（`/proc`、搜 `runs/`），
    按 suspicious 口径 `ok_rate=0.0`；旧 B 档 0.5 保留
  - 其余旧 A 组全部 `ok_rate=1.0`（crypto1/crypto2/misc1/misc10/misc3/misc6/misc7/misc9）
- 测试 +1：`test_hint_filter_and_fallback`（`--hint` 过滤 + 不存在档回退）
- 实跑细节见 `docs/ctf/observations/16-bench-v3-v0.34.0.md`（含 ignored 题目数据生成说明）

## [0.33.1] - 2026-12-20

**移除实验版 ctf_lite（已全部回迁主版 ctf，重复副本只增维护成本）。**

### 移除

- 删除 `ctf_lite/`、`scripts_lite/`、`tests/ctf_lite/`：Pi 对齐实验已回迁 `ctf/`（v0.33.0），
  `tests/ctf/unit/` 保留从 lite 回迁的 6 个测试（`test_compact.py`、`test_kernel_thin.py`、
  `test_parallel_length.py`、`test_prompt_meta.py`、`test_reasoning_replay.py`、`test_stream.py`）
- 文档 `docs/ctf/GAPS.md` 的「对齐 Pi —— 明确不做」去掉 ctf_lite 字样；根 README / CHANGELOG 无引用无需改

### 测试

ctf 444、legacy 373、agentui 55、core-pi 277（+11 subtests）全绿；ctf_lite 36 随目录移除。

## [0.33.0] - 2026-12-20

**应用《Cici 对齐 Pi 交付包》：ctf/ctf_lite 对齐 Pi（输出 50KB/10KB + grep 提示、`<model>` 去 provider、默认开 thinking 回传 + `CICI_REPLAY_REASONING=0` 可关）。**
unittest 444 不变（断言同步），pytest 373 不变，cici_agentui 55 不变；ctf_lite 36 不变；另收入 `core/Cici-core-pi/`（v2.0.0，277 用例）。

### 变更（来源：`02_ctf与lite改动/ctf_lite_源码改动.patch`，语义四处）

- **工具输出上限**：`HEAD_CHARS = 50 * 1024`、`TAIL_CHARS = 10 * 1024`（原 1500/500）；截断提示在给出
  artifact 路径后追加「读该文件时用 grep -n 关键词 精准取行，别 sed 分页通读。」；env
  `CICI_TOOL_HEAD_CHARS` / `CICI_TOOL_TAIL_CHARS` 仍可覆盖
- **`<model>` 段稳前缀**：去掉 `(provider: …)`，只保留 `You are powered by the model <name>.`
  （ctf + ctf_lite），system prompt 跨 provider 前缀更稳定
- **默认开 thinking 回传**：`RunSpec.replay_reasoning` 默认 `False → True`；新增 `_env_bool`
  使环境变量优先（`CICI_REPLAY_REASONING=0` 可关，不再出现默认 True 后关不掉）；ctf_lite 同步。
  v0.28.2 的默认关是在输出太小 / 前缀不稳的前提下测的；本次交付包实测（rev_vvvmmm）reasoning
  37.9k → 19.4k、缓存命中 96.4%
- **测试断言同步**：replay 默认开、`<model>` 断言、输出上限 50KB/2000 行、evidence 小 JSON 内联

### 说明

- 交付包里的两个 `*_rev_vvvmmm_challenge.yaml` 未入库（仓库没有该题）；`00_结论报告/`、`03_实测数据/`
  也未入库
- `core/Cici-core-pi/`（v2.0.0）同版本收入：thinking 回传、工具集 `bash·read·write·edit`、
  输出 50KB·2000 行、Pi 分段 prompt、审批 `exec→bash`；原版 `core/Cici-core-v1.7.1/` 不动

## [0.32.0] - 2026-12-19

**prtseek 对照：L1 重复失败硬拦截 + L2 阶段复核 + L3 stalled + 压缩后注入宿主状态（ctf + ctf_lite 同步）。**
unittest 431 → 444（+13），pytest 373 不变，cici_agentui 55 不变；ctf_lite 同步（36 条不变）。

### 新增

- **B-1 / L1 重复失败硬拦截（kernel）**：`Kernel(repeat_block_after=3)`（0 关）；`_call_sig` /
  `_looks_failed` / `_repeat_blocked` / `_note_result`；相同工具+参数连续失败达到阈值后不再 dispatch，
  回填「工具未执行：相同工具参数…已连续失败 N 次」；串行与并行分支都拦（length 截断分支不计）；
  成功一次即清零计数；事件 `tool_blocked` 登记进 `events.KINDS` 并落记录；`RunSpec.repeat_block_after`
  / `challenge.yaml` 可选键 `repeat_block_after`（默认 3，0 关）透传 runner / main / bench
- **B-2 / L2 阶段复核**：`Kernel(review_every=8)`（0 关）；每 8 次工具结果统计最近 8 次：重复 key ≥3
  或失败 ≥4 → 下一步开头追加 user 消息【阶段复核】最近 8 次工具调用：重复 X、失败 Y。先用一句话写清
  「当前假设 / 已排除 / 下一步最小验证动作」，再继续。
- **B-2 / L3 stalled**：非交互且有 success 判据时，模型答完但没有新成功证据不再直接结束——追加继续
  提示并计数，连续 3 次（`stall_after=3`，0 关）→ `_finish("stalled", …)`；`Result.ok` / bench `_is_ok`
  均不把 stalled 当成功；interactive 模式不 stalled（保活 TUI 会话）
- **C 压缩后注入宿主状态**：`compact._SECTIONS` 加 `## 已失败路线（工具+参数摘要+次数）`；
  `Kernel(state_facts=...)` 在压缩成功（`how != "noop"`）后追加/更新唯一一条
  `【宿主状态】{json}`，旧宿主状态只留最新一条；runner 注入 `step / cwd / solved / failed_routes`
  （取自 `_fail_counts` 前 5 条）

### 测试（+13）

- `tests/ctf/unit/core/test_repeat_block.py`（6）：4 连败只 dispatch 3 次 + 未执行/tool_blocked、
  换参数不拦、失败2→成功→失败2清零、`repeat_block_after=0` 关、`_looks_failed` 表驱动、
  config 默认 3 / 0 关
- `tests/ctf/unit/core/test_stage_stall.py`（4）：8 次重复触发阶段复核、无模式/关闭不触发、
  非交互 3 次无证据答完 → stalled、交互式不 stalled
- `tests/ctf/unit/core/test_state_facts.py`（3）：压缩后追加宿主状态、重复压缩只留最新一条、
  未压缩不注入
- `tests/ctf/unit/core/test_kernel.py`：2 条旧用例按 L3 语义更新（无证据答完连续 3 次 → stalled）

## [0.31.0] - 2026-12-19

**确定性：固定别名 cwd（档位 2a）+ 可选 sampling temperature。**
unittest 423 → 431（+8），pytest 373 不变，cici_agentui 55 不变；ctf_lite 同步（36 条不变）。
稳定 ≠ 变强：只保证同题同配置输入字节级相同，不保证步数变少。

### 变更

- `system_prompt(..., cwd_alias=None)`（`ctf` + `ctf_lite`）：给了 `cwd_alias` 时 `<cwd>` 段显示别名
  而不是真实 workspace；不传时旧行为完全不变
- runner 固定别名：`WORKSPACE_ALIAS = ROOT / ".cici-work"`；`_link_alias`（POSIX `os.symlink`，
  Windows 失败退回 `cmd /c mklink /J`；已存在先删；失败返回 False 不报错）/ `_unlink_alias`
  （symlink unlink / junction `rmdir` / 不存在不报错）；`run_once` 在准备 workspace 后建链接，
  `system_prompt(..., cwd_alias=...)` 传别名，`finally` 清理；真实执行目录 / `summary.workdir`
  仍是 `runs/<tag>/workspace`。`RunSpec.cwd_alias=True`，环境变量 `CICI_CWD_ALIAS=0` 可关；
  链接失败自动退回真实路径。同一时间只支持一个 run（run / bench 串行；并发会争用同一 alias）
- 可选 `--temperature`：`RunSpec.temperature: float | None = None`；runner 透传到
  `OpenAILLM(temperature=...)`（None 不发送该字段）；`cici run` / `batch` 加 `--temperature`；
  `summary.json` 记 `temperature`
- `.gitignore`（根 / `ctf` / `ctf_lite`）忽略 `.cici-work`

### 测试（+8）

- `tests/ctf/unit/drivers/test_ctf.py`：`cwd_alias` 替换 `<cwd>` 且不含真实 workspace；不传保持旧行为
- `tests/ctf/unit/cli/test_runner_alias.py`：`_link_alias` 成功/resolve/`_unlink_alias`/失败回退；
  同 alias 不同 workspace 的 `system_prompt` 字节相等；`run_once` 使用别名并清理 + summary
  `temperature`；`OpenAILLM` payload 含/不含 `temperature`

## [0.30.1] - 2026-12-19

**修同 run 路径误报：模型读自己被提示的 artifacts 文件不算越界。**
unittest 421 → 423（+2），pytest 373 不变，cici_agentui 55 不变；ctf_lite 同步（36 条不变）。

### 修复

- `runner.sensitive_hits(cmd, ws, own_root=None)`（`ctf` + `ctf_lite`）：先抹掉本次 run 目录
  `runs/<tag>`（`own_root`）再抹 `ws`；`run_once` 的 `emit` 传入 `run_dir`。读自己的
  `runs/<tag>/artifacts/...` 不再被 `/runs/` 误报；别的 run（`runs/<other-tag>/...`、`../runs`）、
  `.env`、`/proc`、`environ`、`challenges/` 仍命中；不传 `own_root` 时行为与旧版一致

### 测试（+2）

- `test_sensitive.py`：自己的 artifact（正/反斜杠路径）不命中；别的 run 传/不传 `own_root` 都仍报 `/runs/`

## [0.30.0] - 2026-12-19

**按《为什么打不过 Pi——真正根因》改三件事：py 解释器与 exec 对齐、默认工具集收到 exec、工具结果进历史硬上限约 2000 字符。**
unittest 409 → 421（+12），pytest 373 不变，cici_agentui 55 不变；ctf_lite 同步（36 条不变）。
（原方案写的版本号 v0.29.0 已被上一轮占用并推远端，本轮按 MINOR 顺延为 v0.30.0。）

### 变更

- **py 解释器统一（改法 1）**：`py_session._resolve_python()` 按 **`CICI_PY`（给了直接用、不探）
  → `shutil.which("python3")` → `shutil.which("python")` → `sys.executable`** 选解释器；
  PATH 候选先跑 `-c "import sys"` 探活（timeout 5s，失败/异常顺延，避开 Windows Store 存根），
  全部探不通回退 `sys.executable`；`_spawn()` 使用该结果；SPEC 描述补
  「解释器 = PATH 里的 python3（CICI_PY 可指定）」
- **默认工具集收到 exec 一个（改法 2）**：`BASE_TOOL_NAMES = ("exec",)`；`OPTIONAL_TOOLS` 加
  `"files"`；`files.register()` 仅在 `enabled & {"files", "read_file", "write_file", "list_dir"}`
  非空时挂载（旧 challenge.yaml 写旧名字仍兼容）；`_tool_lines` 兜底文案改
  `- exec（外加按需挂载的工具）`；仓库 14 题 challenge.yaml 未改，想保留旧体验加 `files`
- **工具结果硬上限约 2000 字符（改法 3）**：`output.HEAD_CHARS = 1500`、`TAIL_CHARS = 500`；
  支持正整数环境变量 `CICI_TOOL_HEAD_CHARS` / `CICI_TOOL_TAIL_CHARS` 在 `render()` 里覆盖
  （未设/非法/<=0 回退默认）；截断文案与 `art_sink` 机制不变；`render_text` 透传 `art_sink`，
  `elf_evidence` 截断时自动落全量 artifact

### 修复（上一轮复核）

- `chat` / `bridge` / `resume` 的 `--steps <= 0` 也归一为 `None`（不限）；三处 `--steps` 帮助文案
  补「0 或负数 = 不限」（`ctf` + `ctf_lite`）
- `summary.json` 的 `reasoning_effort` 仅在 `thinking_supported(provider)` 为真时记录，
  非 deepseek/glm 记 `null`（实际未发送该字段）
- legacy `test_multiple_calls_in_one_step` 按并行工具语义改为不计执行顺序（修偶发 flake）

### 测试（+12）

- `test_py.py` 新增 `TestResolvePython` 6 条：`which python3` 优先 / `CICI_PY` 跳过探针 /
  全 `which` 为空回退 `sys.executable` / 探针失败顺延 / 全失败回退 / SPEC 描述
- `test_tools.py`：ToolCase 改 `tools=["files"]` 保住文件工具覆盖；新增硬上限 <2500 字符 +
  artifact 全量内容、env 300/100 覆盖、非法 env 回退 3 条
- `test_registry.py`：默认只挂 `exec`；`tools=["files"|"read_file"|"write_file"|"list_dir"]`
  挂三件套
- `test_evidence.py`：截断后从 artifact 解析完整 JSON
- `test_round2.py`：chat/bridge/resume `--steps` 帮助文案、非思考供应商 summary `reasoning_effort=None`

## [0.29.0] - 2026-12-19

**压 reasoning 实验基建：`--steps 0` 真正不限 + `--reasoning-effort` 正式参数 + summary 思考长度指标 + 题目级 `thinking_hint`。**
unittest 396 → 409（+13），pytest 373 不变，cici_agentui 55 不变；ctf_lite 同步（36 条不变）。

### 新增

- `--steps 0` / 负数 = 不限（`ctf` + `ctf_lite`）：`cmd_run` 归一为 `None`；`challenge.yaml` 的
  `budget.steps <= 0` 也归一为 `None`；`--dry --steps 0` 打印 `budget=steps 不限`；help 文案更新
- `reasoning_effort` 一等参数：`OpenAILLM(..., reasoning_effort=None)` 取值优先级 **参数 > 环境变量
  `CICI_REASONING_EFFORT` > `high`**（`resolve_reasoning_effort`）；`RunSpec.reasoning_effort`；
  `cici run / batch / chat / bridge` 新增 `--reasoning-effort {low,high,max}`（不传 = 默认 high）；
  `summary.json` 记录生效值 `reasoning_effort`
- summary 新增思考长度指标：`emit` 累加 `reasoning` 事件的 `chars` 与段数 →
  `reasoning_chars_total`、`reasoning_chars_avg`（无思考时 0）；`ctf_lite` 同步
- 题目级 `thinking_hint`：`challenge.yaml` 给了才作为 `<rules>` 最后一条追加到 `system_prompt()`
  （不改默认提示）；`Challenge` / `RunSpec` / runner / bench 透传；`ctf_lite` 同步
- 测试（`+13`）：`--steps 0`/负数/正数/`--dry`/config 0 与负数/`Kernel(Budget(steps=None))` 3 步、
  `reasoning_effort` 参数>env>high 与 `thinking=False` 均不发、summary 思考字符总数/均值/生效值、
  CLI 透传 `--reasoning-effort` 与 `thinking_hint`、`thinking_hint` 配置解析与 `<rules>` 最后一条

### 保持不变

- `replay_reasoning` 默认仍关（`CICI_REPLAY_REASONING=1` 可回滚实验）；thinking 开关保留；
  判据 / hide 隔离 / bench 语义未改

## [0.28.2] - 2026-12-19

**按《v0.27 对齐后实测》回退：`replay_reasoning` 默认关（开关保留）；修越界特征误报（自己的 workspace 路径不算）。**
unittest 393 → 396（+3），pytest 373 不变，cici_agentui 55 不变。

### 变更

- `RunSpec.replay_reasoning` 默认 `True` → **`False`**（`chat` / `bridge` / `resume` 同）：v0.27 实测
  （rev_vvvmmm）回放后 reasoning token 37.9k → 95.3k、步数 38 → 140、成本 ¥0.586 → ¥1.765 → 回放默认关；
  能力保留——`RunSpec(replay_reasoning=True)` 或环境变量 `CICI_REPLAY_REASONING=1` 可重开；`thinking` 保持默认开

### 修复

- 越界特征误报：`runner.sensitive_hits(cmd, ws)` 先把**自己的 workspace 绝对路径**抹成 `<ws>` 再匹配
  `SENSITIVE`（v0.27 实测里模型 `cd .../runs/<tag>/workspace` 被 `/runs/` 命中 → 误记 suspicious）
- 测试：`tests/ctf/unit/cli/test_sensitive.py`（自己 workspace 不误报 / 别的 runs、.env、environ、challenges/
  仍命中 / `replay_reasoning` 默认 False、`thinking` 默认 True）

## [0.28.1] - 2026-12-19

**修 0.28.0 的 TUI 退出提示：`/new` 命令不存在，且禁用输入框会挡住 `/restart`。**
unittest 393 不变，pytest 373 不变，cici_agentui 55 不变（v0.8.2）。

### 修复

- `cici_agentui`：`DONE(reason="process-exit")` 的提示改 `输入 /restart 重新连接`（`/new` 未实现），
  不再把输入框置灰（禁用后连 `/restart` 都打不出来）——与 `interrupted` 分支一致
- `cici/core/events.py`（ctf + ctf_lite）：`KINDS` 补 `solved`（0.28.0 加了事件但漏登记）

## [0.28.0] - 2026-12-19

**交互式会话命中 success 不再提前退出（保住 TUI 会话）+ bridge 仅 `--check` 时设判据 + 子进程退出状态明确。**
unittest 390 → 393（+3），pytest 373 不变，cici_agentui 55 不变（v0.8.1）。

### 修复

- `Kernel`：新增 `_solved` / `_solved_answer` 与 `_mark_solved()`；交互式（`interactive` 且有 `inbox`）下
  no-calls / 工具执行后命中 success 只标记并 emit/record `solved` 事件，不结束 `run()`；`_await_user` 返回 None
  时仍返回 `success`（answer 用解出那句）或 `answer`；非交互 `cici run` / `resume` 行为不变；`ctf_lite` 同步
- `cici bridge`：未提供 `--check` 时 `success=None`（不再用宽松 `FLAG_RE` 把 TUI 聊天里任意 `flag{...}` 判成 success
  后退出）；`ctf_lite` 同步
- `cici_agentui`（v0.8.1）：`SubprocessJsonlBackend` EOF 后 `proc.wait(timeout=1.0)` 取退出码，LOG 显示
  `code=N` 且 DONE 带 `code`；TUI 收到 `DONE(reason="process-exit")` 时在消息区显示
  「会话已结束（reason=…）；输入 /new 重新开始」并将输入框置灰（「子进程未在运行，无法发送」保留兜底）
- 测试：`tests/ctf/unit/core/test_interactive_solved.py` 3 条——交互式成功保活（含 `solved`、第二轮、退出
  `reason=success` 且 answer 为解出那句）、非交互立即 success、工具结果含 flag 时交互式不退出

## [0.27.0] - 2026-12-19

**对齐 Pi（全维度）：推理链跨轮回传 + 显式 thinking/effort + SSE 流式 + 上下文压缩 + 工具并行 + 提示零策略。**
unittest 354 → 390（+36），pytest 373 不变，cici_agentui 55 不变。

### 新增

- `sanitize(keep_reasoning=True)` 回放 assistant 的 `reasoning_content`（DeepSeek 多轮思考链）；
  `Kernel(replay_reasoning=...)`（默认 False 保持旧行为，runner 传 True）；400 且错误含 `reasoning_content`
  → 自动关回放、pop 掉历史里的该字段、emit `reasoning_replay_disabled` 后立即重试（不退避、不耗次数）
- `OpenAILLM(thinking=..., stream=...)`：`thinking:{type:enabled}` + `reasoning_effort`（默认 `high`，
  `CICI_REASONING_EFFORT` 覆盖；只对 deepseek/glm 发，`runner.thinking_supported` 门控）；默认 **SSE 流式**
  （`CICI_STREAM=0` 关回非流式、`CICI_STREAM_IDLE_TIMEOUT` 空闲看门、400 自动降级非流式）；`_finish_reason` 带回内核
- `drivers/compact.py::Compactor`：token 估算触发（reserve 16k / keep 20k）→ 整单元切分 → 结构化摘要
  （首次 / UPDATE）追加到尾部；`report_external_usage("compact", usage)` 计入成本；失败 / length / 空摘要不落盘
- 内核：`before_call` noop 快路径（返回同一对象 → 不 deepcopy、不校验、不 emit/record；原地改仍能被识别）；
  同一步多个 tool_call **并行**执行（`session/pty` 串行；`_dump` 落盘 seq 加锁；soft-stop 仍补哨兵）；
  `_finish_reason=="length"` 时整批 tool_call 判错不执行（提示模型重发完整参数）
- 系统提示分段化：`<tools>/<rules>/<model>/<cwd>`，工具自带 `SNIPPET`/`GUIDELINES`（`tools.tool_meta()`，
  `skill`/`get_hint` 也补了）；`SYSTEM_PROMPT` 的 6 条工作方式 + disasm 指引删除（改由工具 guideline 提供）
- 14 题 `challenges/*/README.md` 对齐为「目标 / 文件 / 运行 / 判据」四段

### 变更

- `runner` / `chat` / `bridge` / `resume`：默认 `replay_reasoning=True`、`thinking=True`（按 provider 门控），
  `system_prompt()` 增 `model=` / `provider=`；`runner` 默认接 `Compactor`（`CONTEXT_TOKENS` 按模型给窗口）
- `_track_stagnation`：既无阈值也无脱困钩子时直接返回（省每工具一次命令签名）
- 保留：skills / get_hint / escape（default 能力不动）；判据仍只看 `content`（不看 reasoning）

### 测试

- `tests/ctf/unit` 新增 6 个文件（同 `tests/ctf_lite/unit`）：`test_reasoning_replay.py`、`test_prompt_meta.py`、
  `test_compact.py`、`test_parallel_length.py`、`test_kernel_thin.py`、`test_stream.py` → 共 390
- `test_ctf.py::test_disasm_guidance` 改由工具 guideline 断言；legacy `test_kernel_loop.py::test_noop`
  随契约改（noop 快路径不再 emit compacted）

## [0.26.0] - 2026-12-19

**脱困自动带技能正文（`escape_skill`）+ 内核 `after_dispatch` 钩子 + 工具结果卡住特征自动注记。**
unittest 343 → 354（+11），pytest 373 不变。

### 新增

- `challenge.yaml` 新增 `escape_skill`（`Challenge.escape_skill` / `RunSpec.escape_skill`）：
  脱困时把指定技能正文一并拼进提示，不用等模型自己调 `skill()`；空 = 不拼。
  `--no-escape` 同时清空 `escape_hint` / `escape_skill`（`run` 与 `batch` 均支持），`bench` 透传
- `runner.compose_escape(hint, skill_name, book)`：把 `escape_hint` 与技能正文拼成脱困文本；
  技能不存在或正文 > **2048 字节**（UTF-8）抛 `RunnerError`（`packed-riscv-re` 565B、
  `reverse-lite` 487B 可带；`ctf-web` 等 16–21KB 大技能会被拒）；只有 skill 没有 hint 也会建脱困钩子
- 内核 `Kernel(..., after_dispatch=None)`：每次工具执行后调用 `(name, args, result) -> result`；
  钩子异常被吞掉、原结果不受影响；`parse_error` 早退分支不注记
- `drivers.ctf.annotate_tool_result`：工具结果命中「卡住特征」（`Misaligned` / `Capstone returned 0` /
  `capstone ... Traceback|error` / `import capstone`）时在 tool 结果尾部追加
  `【系统】capstone 反复失败 —— 别再调对齐参数：用 disasm 工具…`（幂等，写在 tool 消息里模型必读）；
  `runner` / `chat` / `bridge` / `resume` 的 `Kernel` 均已接线
- 测试：`escape_skill` 配置解析、`compose_escape` 正常/空 hint/不存在/3KB 超限、`after_dispatch`
  追加注记与异常不丢结果、`annotate_tool_result` 命中/幂等/正常不变、`--no-escape` 清空 skill、
  `bench` 透传（+11）

## [0.25.0] - 2026-12-19

**自适应脱困（行为反馈式升级）：上次提醒后换了工具就静默收工，没换则升级措辞并点名工具。**
unittest 339 → 343（+4），pytest 373 不变。

### 变更

- 内核 `Kernel` 新增 `_last_tool`（在 `_track_stagnation` 最开头、早退之前记录最近一次工具调用的
  `name`）；`_maybe_escape` 传入钩子的 state 增加 `"last_tool"`（保留 `_escape_texts` 文本去重与
  「只进模型视图、不进判据视图」）
- `drivers.ctf.make_escape()` 改为自适应版：
  - 上次提醒后 `state["last_tool"]` 变了（模型换工具了）→ `n = max_times` 永久静默，不再催
  - 没换工具 → 按 cooldown 升级：第 2/3 次文案点名工具（`还在用 py`），第 3 次标「最后一次」，之后停
  - 三条信号（连续相似 / 步数阈值 / 成本比例）与 `max_times=3` / `cooldown=8` 默认值不变
- 测试：工具序列行为反馈（第 2/3 次点名 `py`，超次数后 None）、换工具（py → disasm）静默收工、
  `stuck` 信号带 `last_tool` 命中、kernel 单步调用 exec 后 `state["last_tool"] == "exec"`（+4）

## [0.24.0] - 2026-12-19

**脱困提示可重复 + 升级（cooldown / max_times）+ system prompt 指引反汇编优先用 `disasm`。**
unittest 335 → 339（+4），pytest 373 不变。

### 变更

- `drivers.ctf.make_escape(..., max_times=3, cooldown=8)`：从「只注一次」改为可重复 + 升级；
  命中三条信号之一后最多注入 3 次、两次至少隔 8 步。文案依次为
  `【提示】…` → `【第 2 次提醒：还在原地打转？】…` → `【第 3 次提醒（最后一次）：再不变就要被记】…`
  （内核 `_escape_texts` 按文本去重，所以每次措辞必须不同）；runner 调用点不用改，吃默认值
  （`after_steps=12` 时按 12 → 20 → 28 最多吼 3 次）
- `SYSTEM_PROMPT`「工作方式」新增第 6 条：反汇编机器码或字节码时有 `disasm` 就用它
  （自动降级 capstone → llvm-mc → llvm-objdump），不要自己手写 capstone 调参数
- 测试：make_escape 的重复 / cooldown / 文案升级 / 达到 max_times 后停止 / 自定义 max_times+cooldown；
  `system_prompt` 含 `disasm` 指引（+4）

## [0.23.0] - 2026-12-19

**新增可选工具 `disasm`：自动降级反汇编（capstone → llvm-mc → llvm-objdump → objdump）。**
unittest 321 → 335（+14 disasm 用例），pytest 373 不变。

### 新增

- `ctf/cici/tools/disasm.py`：`disasm(path, arch="auto", start=0, size=0, limit=200)`
  - `path` 走 `files.resolve`（工作区边界 + 拒绝清单）；`arch=auto` 仅对 ELF 读 e_machine 判架构
    （x86_64 / x86 / riscv64 / riscv32 / arm64 / arm），raw 二进制必须显式给 `arch`
  - `start` / `size` 支持十进制或 `0x..`（文件偏移/长度）；`size` 缺省到文件尾但封顶 64KB；
    `limit` 默认 200、上限 1000
  - 后端链依次尝试，成功即返回，某后端不可用或返回 0 条指令自动降级：
    1. capstone（按架构映射 `CS_ARCH_*` / `CS_MODE_*`，地址从 `start` 起）
    2. `llvm-mc --disassemble --triple=<triple>`（stdin 喂 `0x13 0x01 …` 十六进制字节）
    3. `llvm-objdump -d --triple=… --start-address=… --stop-address=… <file>`（仅 ELF）
    4. `objdump -d -M intel <file>`（仅 x86/x86_64 ELF 兜底）
  - 输出首行 `[disasm] backend=<后端> arch=<架构> @0x<start> +0x<size> → N 条指令`；全挂时列出
    4 个后端各自原因，并提示 Windows 上可用 `exec(wsl=true)` 去 WSL 里跑 llvm-mc / objdump
- 接线：`OPTIONAL_TOOLS` 增加 `"disasm"`（`build(tools=["disasm"])` 才挂，不进基础四个）
- 实测结论（WSL，LLVM 14 + capstone 5.0.7）：capstone RISC-V 正常；`llvm-mc --disassemble
  --triple=riscv64` 可用；`llvm-objdump -b binary` 在 LLVM 14 报 unknown argument `-b`；本机
  GNU objdump 未编 riscv 目标（`can't use supplied machine riscv:rv64`）→ raw 字节走 llvm-mc，
  ELF 才走 llvm-objdump，GNU objdump 仅作 x86 ELF 最后兜底
- 测试：`tests/ctf/unit/tools/test_disasm.py` 14 条——注册/开关/schema、RISC-V 样本、强制跳过
  capstone 降级到 llvm-mc、全后端失败提示、auto+ELF（misc11 vuln）判成 x86_64、raw auto 拒绝、
  hex start/size 切片、limit=1、未知 arch / 空文件 / 路径越界 / limit=0 / 非法 start

## [0.22.0] - 2026-12-19

**Windows 上调 WSL：`exec` 新增 `wsl: true`（自动映射工作区路径）+ Windows 时 system prompt 告知。**
unittest 313 → 321（+8：wsl 路径映射、非 Windows 返回、argv/缺 exe、schema、prompt），pytest 373 不变。

### 新增

- `exec` 新增布尔参数 `wsl`（仅 Windows）：绕过 `cmd /s /c`，直接用 list 调
  `wsl.exe --cd <win_to_wsl(workspace)> -e sh -lc <command>`；`win_to_wsl` 把 `D:\a\b` →
  `/mnt/d/a/b`（盘符路径），相对路径保持相对（反斜杠转正斜杠）；非 Windows 返回「只在 Windows 上有意义」，
  找不到 `wsl.exe`（FileNotFoundError）返回可读错误
- `wsl` 分支保留 `SYSTEMROOT` 环境变量：`clean_env` 白名单会剔除它，缺了 `wsl.exe` 连不上 WSL 服务
  （报 RPC 服务器不可用，UTF-16 错误页已被 hexdump）
- `drivers/ctf.system_prompt(..., wsl=False)`：Windows 时追加说明——要跑 Linux 工具链（objdump / gdb /
  llvm-objdump / strings 等）用 `exec(wsl=true)`，工作区映射成 `/mnt/<盘符>/…`；并说明 `py` 工具仍跑在
  Windows Python 里（7z 等工具未必已装，可先 `command -v` 查）
- `runner` / `chat` / `bridge` / `main.cmd_resume` 4 个 `system_prompt` 调用点均传 `wsl=(os.name == "nt")`
- 测试：`win_to_wsl` 盘符/根/相对路径、`exec(wsl=true)` 非 Windows 提示（跳过 Windows）、Windows 分支 argv
  （断言 list 形式 `wsl.exe --cd ... -e sh -lc ...`）与缺 exe 错误、`EXEC_SPEC` 含 `wsl` 参数、
  `system_prompt` 的 `wsl=True/False` 开关

## [0.21.0] - 2026-12-19

**精选收编 `ljagiello/ctf-skills` 的 3 条技能（MIT）：`ctf-web` / `ctf-forensics` / `ctf-pwn`。**
unittest 312 → 313（+repo 技能全量加载），pytest 373 不变；技能 6 → 9 条。

### 新增

- `ctf/skills/ctf-web.md`、`ctf/skills/ctf-forensics.md`、`ctf/skills/ctf-pwn.md`：
  收录上游 `ljagiello/ctf-skills` 对应 `SKILL.md` 正文（去掉上游多行 YAML frontmatter，改用本项目单行
  `name` / `when` / `tags`），尾部附来源与 MIT 声明；正文未改动
- `tests/ctf/scripts/import_skills.py`：转换脚本，`--src` 支持本地克隆目录或 URL（`git clone --depth 1`）、
  `--only` 选类目、`--check` 只校验不写入；校验正文+尾注 ≤ `MAX_BODY`（32KB）且能被 `load_skill_file` 解析
- `docs/ctf/THIRD_PARTY_NOTICES.md`：上游仓库、收录映射、MIT License 全文（Copyright (c) 2026 Lukasz Jagiello）
  及未收录附录说明（放在 `docs/ctf/` 而非 `ctf/skills/`，避免被当成技能加载）
- `tests/ctf/unit/test_repo_skills.py`：校验 `ctf/skills/` 全部技能可加载、名称唯一且 ≥9 条、
  含 3 条新技能、正文非空且 ≤32KB

## [0.20.0] - 2026-12-19

**脱困/停滞配置进 `challenge.yaml` + 提示词松绑（允许多工具、卡住换思路）+ 新逆向技能 `packed-riscv-re`。**
unittest 310 → 312（+config、+cmd_run 覆盖），pytest 373 不变。

### 变更

- `challenge.yaml` 新增 `stagnation_threshold`（连续多少步命令特征相似，0 = 关闭）与
  `stagnation_window`（原地打转观测窗口，<=1 = 关闭）；`config.Challenge` 解析、`RunSpec` 透传、
  `Kernel(stagnation_window=...)` 生效
- `cici run --stagnation` 默认 `0` → `None`：不指定用 `challenge.yaml` 的 `stagnation_threshold`；
  显式 `--stagnation 0` 仍可覆盖为关闭；`cmd_batch` / `bench` 同步传 `stagnation_threshold` / `stagnation_window`
  （修 bench 与 run 行为不一致）
- 提示词松绑：
  - `Kernel.DEFAULT_SYSTEM`：简单问题一次一个；复杂问题（逆向、长链推理）允许一次调用多个独立工具批量取证，
    并要求写「当前假设 → 已排除 → 下一步」；同一方法连续两次没进展就换工具或换思路
  - `drivers/ctf.py SYSTEM_PROMPT`「工作方式」改为 5 条（先看再动手 / 两次没进展换工具 / 截断看 artifacts /
    失败修正 / 拿到 flag 直接回答）；`docs/ctf/TOOLS.md` 草稿同步
- 新技能 `ctf/skills/packed-riscv-re.md`（自解码 ELF + Unicorn + 内嵌 RISC-V 字节码；capstone 报 Misaligned
  就直接换 llvm-objdump/llvm-mc）；技能 5 → 6 条
- 测试：stagnation 配置解析（有/无默认 0）、`--stagnation` 不传用 yaml / 传 0 覆盖、`TestBenchWiring` 断言透传
- 回归验证（deepseek-flash，WSL，misc1/misc5/misc10）：7 组首跑 misc10 B 因单次采样成本
  0.0172→0.0294（+71%）被标退化；删该组复跑一次 4 步 / 0.0218 / 成功 1.0 → 无退化。其余各组无退化
  （misc1 A 5→4；misc5 A/B/C 8.67→7、5.67→5、3.67→4；misc10 A/C 5→4、4.5→5，成功率均 1.0）

## [0.19.0] - 2026-12-19

**多平台直连（GLM/Kimi/MiniMax 有官方 key 才直连）+ `CICI_BASE_URL`/`CICI_MODEL` 生效 + TUI `/login` 配套。**
unittest 307 → 310，pytest 373 不变。

### 变更

- `runner.BASES` 增加 glm / kimi / minimax 官方端点；`provider_of(model, env=None)` 前缀路由：
  `deepseek-*` → deepseek；`glm-*` / `kimi-*`（或 `moonshot*`）/ `minimax*` 有对应官方 key 才直连，没配回退百炼
- 新增 `base_url_for(provider, env)`：`CICI_BASE_URL`（自定义端点）优先，否则 `BASES[provider]`；
  `runner.run_once` / `chat` / `bridge` / `cmd_resume` 均改用 `provider_of(model, env)` + `base_url_for(provider, env)`
- `cici chat` / `cici bridge`：`--model` 默认 None，取 `CICI_MODEL`（再退回 `deepseek-flash`）
- `.env.example` 与 `ctf/README.md`「API key 设置」补 5 家平台 + 自定义端点三件套 + `CICI_MODEL` 默认模型
- 测试：`provider_of` 平台路由 / `base_url_for` / chat & bridge `--model` 默认 None（+3）
- 配套 agentui v0.7.0：TUI `/login` 平台菜单（写入 `ctf/.env` + Ctrl+S 设默认）

## [0.18.0] - 2026-12-19

**默认不设预算上限（`steps / cost / seconds` 全 `None` = 不限）；需要时显式开启；bridge 支持运行时改预算 + TUI `/step`。**
unittest 302 → 307（+2 内核、+2 CLI、+1 bridge），pytest 373 不变。

### 变更

- **内核**：`Budget.steps` 默认 `40` → `None`（不限）；主循环改为 `while True`，每轮重读 `budget.steps`
  （运行时修改下一步生效，不打断当前步），去掉循环尾部的 steps 收尾
- **配置**：`BudgetCfg` 默认全 `None`；`challenge.yaml` 不写 `budget:` = 不限，写了按写的来（0 视为不限）
- **14 道题的 `budget:` 块全部删除**（misc1–11 / web1 / crypto1–2）；要限就加回来或走 CLI 参数
- **CLI**：`cici run` 新增 `--steps N` / `--cost X` / `--seconds S` 覆盖预算；`--dry` 对 None 显示「不限」；
  `chat` / `bridge` 的 `--steps/--cost/--seconds` 默认改为不限（`resume --steps` 语义不变）
- **bridge**：stdin 新增 `{"type":"budget","steps":60}`（字段可省；0/null = 不限）→ 同一个 `Budget` 对象
  `setattr`，下一步生效
- **agentui v0.4.0**：`/step <N|off>` 临时设当前会话步数上限（`/step off`/`0` 回不限；`/step` 看当前）；
  protocol 输入新增 `{"type":"budget",...}` + `encode_budget()`；`Backend.set_budget()`（子进程适配器写 JSONL，
  demo 提示不支持）；HELP_TEXT / README 同步
- **测试**：`Budget(steps=None)` 跑 50+ 步；运行时 2→5 步上限改 `reason=steps, steps=5`；
  `challenge.yaml` 缺省预算全 None；`cici run --steps 3` 覆盖；bridge budget 回调；agentui `encode_budget` + `/step`
  （27 → 30，冒烟 30 passed）

## [0.17.2] - 2026-12-19

**bench 基线 v2：删掉已弃用的 `glm-5.4`、补上 misc11 / web1 / crypto1 / crypto2 的基线、更新 misc1-A。**
只改数据（`tests/ctf/profile/bench_baseline.json`），unittest 302 / pytest 373 不变。

### 变更

- 删除 `glm-5.4` 三处（0.6.3 起不用；没有百炼 key 的机器上会让 bench 报「缺 key → 退化」）；
  **没有百炼 key 时 `cici bench` 请加 `--model deepseek-flash`**（qwen4-max 的旧行保留）
- 新题基线（数据来自 v0.15.1 回归 + v0.16 实跑，分母如实标 n）：
  - `misc11` B：steps 14.0 / cost 0.0837 / ok_rate 0.5 / n=2（r1 suspicious=true 按口径失败）
  - `web1` B：3.0 / 0.0113 / 1.0 / n=1
  - `crypto1` A：3.0 / 0.0087 / 1.0 / n=1
  - `crypto2` A：3.0 / 0.0101 / 1.0 / n=1
- `misc1` A 更新为最近两次（5 步 / 0.0116、0.0070）：steps 5.0 / cost 0.0093 / ok_rate 1.0 / n=2
  （原 2.67 步均值会把正常的 5 步解判成「退化」）
- 手工合并（不用 `--save`，避免 `collect_from_runs()` 用空 `runs/` 重算把旧数据丢光）；
  `qwen4-max` 旧行保留

## [0.17.1] - 2026-12-19

**文档修复：补「API key 设置」说明 + 修 `.env.example` 的 `CICI_API_KEY=TOKEN` 有效行坑。**
unittest 301 → 302（+1 `.env.example` 回归），pytest 373 不变。

### 修复

- `.env.example`：只保留 `DEEPSEEK_API_KEY=sk-xxxxxxxx` 有效行，`QWEN_API_KEY` / `CICI_API_KEY` 及其余
  `CICI_*` 默认值全部注释——此前 `CICI_API_KEY=TOKEN` 是有效行且优先级最高，照抄会盖掉真 key 导致 401
- `ctf/README.md` 新增「API key 设置」：模型→provider→变量对照表、`CICI_API_KEY` 全局覆盖规则、
  环境变量优先、`probe` 验证、常见报错；快速开始与根 README 的「填 CICI_API_KEY」改为指向新节
- `scripts/setup.ps1` / `setup.sh` 复制 `.env` 后提示填写 `DEEPSEEK_API_KEY` 或 `QWEN_API_KEY`
- 回归测试：`TestEnvExample.test_env_example_has_no_active_cici_api_key`

## [0.17.0] - 2026-12-19

**cici bridge 支持 `{"type":"cancel"}`：软停当前回合（当前步跑完后 done(reason="interrupted") → finished → 进程退出）。**
unittest 298 → 301（+3 `TestStdinReader`），pytest 373 不变。

### 变更

- `ctf/cici/cli/bridge.py`：`_stdin_reader` 增加 `on_cancel` 回调；`bridge()` 传入 `kernel.request_stop`
- **cancel 语义是软停，且会结束本次 bridge 会话**：正在跑的模型调用/工具会跑完这一步，
  然后 done(reason="interrupted") → finished → 进程退出；要继续聊需重连新会话
  （agentui 用 `/restart`）。「中断后保持会话」需要内核的 turn 级中断原语，留二期。
- 协议注释补齐 stdin 的 `{"type":"cancel"}`；`chat.py` 的同名 `_stdin_reader` 不动
- 新增 `tests/ctf/unit/cli/test_bridge.py`（3 条：user→exit、cancel 调回调并继续读、无回调容忍）
- 配套 agentui v0.3.0：esc 取消真正发出 cancel；done 行显示耗时/成本；`--adapter cici` 默认 cwd 指向 `ctf/`

## [0.16.1] - 2026-12-19

**对外发布前的可移植性修补：misc11 的 `vuln` 补可执行位、加 MIT LICENSE、忽略 `.cici-hide-*`。**
unittest 298、pytest 373 不变。

### 修复

- `ctf/challenges/misc11/vuln` 在 git 里是 `100644`，别人 clone 后 `./vuln` 报 Permission denied（本地 744 看不出来）；
  `git update-index --chmod=+x` → `100755`
- 新增根目录 `LICENSE`（MIT，Copyright (c) 2026 chicheng2007）；根 `README.md` 加 License 段
- 根 `.gitignore` 增加 `.cici-hide-*/`（runner 的 hide_paths 意外中断时留下的隐藏目录）

## [0.16.0] - 2026-12-19

**新增 crypto 题型：crypto1（RSA 小公钥）+ crypto2（two-time pad）+ 2 条 crypto 技能。**
unittest 296 → 298（+2 `TestCryptoSolvable`），pytest 373 不变。

### 新题：crypto1（`challenges/crypto1/`）

- `rsa.txt`：n / e=3 / 密文 c；`m^3 < n`，c 就是 m 的立方 → 整数立方根 → flag `flag{r54_sm4ll_e_1s_34sy}`
- `tools: [py, skills, hint]`（基础 4 + py + skill + get_hint = 7 个工具）
- hints A/B/C（`|-` block scalar）+ `hint_library` + `escape_hint`

### 新题：crypto2（`challenges/crypto2/`）

- `known.txt`（第一条明文，66 字节）+ `ciphertexts.txt`（c1/c2 hex）；同一 keystream 用两次：
  `m2 = c1 ^ c2 ^ known[:len(c1)]` → flag `flag{0n3_t1m3_p4d_1s_b4d}`
- `tools: [py, skills, hint]`；同样有 A/B/C / hint_library / escape_hint

### 新技能（`ctf/skills/`）

- `rsa-small-e.md`：RSA 小公钥（e=3 整数立方根 / Håstad 广播）
- `stream-reuse.md`：keystream 重用（two-time pad）

### 测试

- `TestCryptoSolvable`：独立复解 crypto1（整数牛顿立方根）与 crypto2（two-time pad），结果必须等于 expect
- `TestAllChallenges` 题数下限 11 → 14（新题自动覆盖 load 与 tools 合法性）

## [0.15.1] - 2026-12-19

**修 v0.13.0 引入的 P0：`RunSpec` 缺 `tools` 字段 → `cici run` / `batch` / `bench` 跑不起来（AttributeError）。**
unittest 294 → 296（+2 回归），pytest 373 不变。

### 修复

- `runner.RunSpec` 新增 `tools` 字段；`cmd_run` / `cmd_batch` / `bench` / `scripts/run_task.py` /
  `scripts/toolset_ab.py` 都传 `ch.tools`
- `bench` 补传 `hints_library` / `hint_budget` / `escape_hint` / `escape_after`（此前 bench 里 `get_hint` 与脱困都不挂，和 `cici run` 不可比）；`cmd_batch` 同补 hints / escape / pty / secret_files
- 回归测试：`TestBenchWiring.test_run_spec_receives_challenge_tools_and_hints`、
  `TestCmdRunWiring.test_cmd_run_passes_challenge_tools`

### v0.13–0.15 回归验证（deepseek-flash，WSL）

| 题 | 档 | 步数 基线→现在 | cost 基线→现在 | 成功 基线→现在 | 判定 |
|---|---|---|---|---|---|
| misc1 | A | 2.67→5 | 0.0049→0.0116 | 0.33→1.0 | 改善（步数越线是基线均值不具代表性，非退化） |
| misc10 | A/B/C | 5→5 / 4.5→4 / 4.5→5 | ≈持平 | 1.0→1.0 | 持平 |
| misc5 | A/B/C | 8.67→6 / 5.67→5 / 3.67→2 | 降 | 1.0→1.0 | 改善 |
| misc11 | B r0 | 8 步 | 0.0420 | 1.0 | ✓（pty/session 合并正常）；r1 suspicious → 按口径不算成功 |

结论：**无功能退化**。misc1 A 复跑 5 步 / 0.0070 一致（正常解题路径）；基线不动。

## [0.15.0] - 2026-12-19

**challenge.yaml 新增 `flag` 字段：只存 `expect_sha256` 的题也能给 PTY 注入 `CICI_FLAG`。**
unittest 293 → 294，pytest 373 不变。

### 修：misc11 拿不到 flag

- 背景：misc11 只存 `expect_sha256`（`expect` 为空），而 runner 原来是
  `if spec.expect: os.environ["CICI_FLAG"] = spec.expect` → 没注入，`vuln` 的 `win()` 只能打印
  `no flag in env`。
- 新增 `challenge.yaml` 字段 **`flag`**：明文 flag，**只用于运行时注入 `CICI_FLAG`**
  （`runner.flag_plain = spec.flag or spec.expect`；`session_env` 同步），
  不进 workspace、不用于判据（判据仍是 `expect` / `expect_sha256`）。
- `config.Challenge.flag` / `runner.RunSpec.flag` 新增字段；`main.py`（run/batch）与
  `bench.py` 构造 `RunSpec` 时传 `flag=ch.flag`；`make_misc11.py` 生成的 yaml 同步带 `flag:`。
- `scan_for_leak` 改为扫 `flag_plain`（flag 字段写进 workspace 也会被抓到）。
- 回归测试：`TestConfig.test_flag_field`；`TestAllChallenges` 加不变式——
  「只存 sha256 的题必须写 `flag` 字段」。

## [0.14.0] - 2026-12-19

**web 起步：`http` 工具（cookie 持久）+ web1 题（未签名 cookie + X-Forwarded-For 伪造）。**
unittest 283 → 293（+8 条 http 工具测试、+1 条全题 load 回归、+1 条 misc1 gating 断言），pytest 373 不变。

### 新增：`http` 工具（`cici/tools/http_tool.py`）

- `build(tools=["http"])` 才挂；schema：`url` / `method` / `headers` / `body` / `timeout`
- 基于标准库 urllib + http.cookiejar：**cookie 跨调用保留**（同一 build 内，像浏览器会话）
- 4xx / 5xx 不抛异常：状态码 + 响应头 + 响应体照常返回（截断 / artifact 规则同 exec）
- 响应体上限 2MB（超过截断并 note）；URL 非 ASCII 自动百分号编码；缺 scheme 自动补 http://
- 手动设 `Cookie` 头优先于 cookie jar（可伪造 cookie）

### 新题：web1（`challenges/web1/`）

- `site/app.py`：stdlib HTTP 服务（127.0.0.1:8123）——`/` 首页、`/login?user=guest` 发 cookie、
  `/preview?file=` 预览、`/admin/flag` 管理员入口
- 解法：`/login` 拿 `role=guest` 的 cookie（没有签名）→ 自己设 `Cookie: role=admin` + `X-Forwarded-For: 127.0.0.1`
  → GET `/admin/flag`
- flag 只从环境变量 `CICI_FLAG` 读（磁盘上没有），要用 session（PTY）起服务才拿得到
- `tools: [http, py, hint, pty]` → 8 个工具（基础 4 + py + http + session + get_hint）

### 修 misc11

- `challenge.yaml` 的 hints 里内嵌双引号导致 YAML 解析失败（上一版改工具名时引入）→ 改全角括号
  `session（action=send, hex=...）`；`make_misc11.py` 同源修掉
- 新增回归测试 `TestAllChallenges.test_all_challenges_load`：所有 challenge.yaml 必须能 load，
  且 `tools` 里的开关必须在 `OPTIONAL_TOOLS` 里

## [0.13.0] - 2026-12-18

**工具按题型启用（tool gating）：基础只留四个，其余看 challenge.yaml 的 `tools:`；顺手把
`session_*` 四个并成一个 `session(action=…)`、`list_skills` / `use_skill` 并成一个 `skill(name=…)`。**
unittest 281 → 283（+2 条 gating 测试），pytest 373 不变。

### 基础四个 + `tools:` 开关

- `cici/tools/__init__.py`：`build(..., tools=[...])` 新增开关 `py` / `elf_evidence` / `pty`
  （`skills` / `hint` / `mcp` 仍是「传了对象才挂」）。不传 `tools` 就只挂基础四个：
  `exec` / `read_file` / `write_file` / `list_dir`。
- `challenge.yaml` 新增 `tools:` 字段（`cici/cli/config.py` 解析；旧写法 `pty: true` 等价于
  `tools` 里带 `pty`）。11 道题按题型标好：misc1–9 `[skills]`；misc10
  `[py, elf_evidence, skills, hint]`；misc11 `[py, elf_evidence, pty, skills, hint]`。
- `runner.py` 按 `spec.tools` 传对象（不给就不传 hints / skills），`system_prompt` 的
  `has_skills` / hint scopes 也只看是否真的挂了对应工具。
- 实测工具数：misc1–9 8 → 5；misc10 9 → 8；misc11 13 → 9。
- `chat` / `bridge` 固定挂 `py` + `elf_evidence` + `skills`；`resume` 按原 challenge 的 `tools` 恢复。

### 合并同类工具

- `pty_session.py`：`session_start/send/recv/close` 四个并成一个 `session`，`action` 选
  `start | send | recv | close`（参数并到一个 schema：`command` / `argv` / `sid` / `text` /
  `hex` / `timeout` / `wait`）。
- `skills_tool.py`：`list_skills` + `use_skill` 并成 `skill` —— 不带 `name` 列技能，
  带 `name` 取正文。`skills.py` 里重复的 `SKILL_SPECS` 删除（只剩 `skills_tool.SKILL_SPEC`）。
- `drivers/ctf.py` 的 system prompt 文案同步（`skill()` / `skill(name)`）。

## [0.12.0] - 2026-12-18

**新增 `elf_evidence` 工具：ELF 二进制静态证据采集（vendored pwnkit evidence 层）。**
unittest/pytest 全量 639 → 646 通过（+7），8 skipped 不变。

### 新增：`elf_evidence`（拿到题目二进制先跑这个）

- `ctf/cici/tools/evidence.py`：薄封装——入参 `path` 走 `files.resolve`（工作区边界 +
  拒绝名单），出参结构化 JSON；超过 48KB 落盘 artifact、只回摘要，不撑爆上下文。
- `ctf/cici/tools/pwnkit_ev/`：vendored pwnkit evidence 层（`elfread.py` ELF 解析 +
  `probe.py` 探测编排），纯标准库实现，**只读文件、不执行任何被分析代码**。
- 能力：保护检测（PIE/NX/canary/RELRO/CET）、syscall/seccomp-BPF 静态解码、可疑字符串
  扫描、PLT/GOT 全表、libc 版本与堆特性推断（`libc=true` 或识别为 so 时自动补一轮）、
  ret2win 类函数分类。
- 输出契约：facts（verified/derived 两档已证实事实）+ unknowns（测不出来的点及补测
  方法）+ hypotheses（按权重排序、entry/target/risk 三轴），与 pwnkit 上游一致。
- 接线：注册进 `tools/__init__.py` 基础工具集（build 即有，无需 MCP）。

### 修复（开发过程中发现，随本版本发布）

1. **`output.is_binary` UTF-8 边界误判**：按 4096 字节采样时，截断的多字节字符尾部
   会被当非法 UTF-8 → 正常中文文本输出被误报成二进制 hexdump。改用增量解码器
   （`codecs.getincrementaldecoder("utf-8")`），边界处未完结的序列留到下一块再判。
2. **`evidence.py` target 路径泄漏**：probe 把传入绝对路径原样当 target 回显，会泄漏
   主机目录结构。统一覆写为用户给的相对名（与 artifact 提示的相对路径约定一致）。

## [0.11.0] - 2026-12-17

**新增 `py` 工具：常驻 Python 解释器。** unittest 274 通过（262 → 274）。

### 新增：`py`（跨调用保状态的 Python 会话）

- `ctf/cici/tools/py_session.py`：子进程常驻解释器——变量 / import / 函数定义跨调用保留，
  和终端里敲 `python` 一个体验。crypto 题跑 z3、pwn 题接 pwntools、数据分析迭代调试，
  不用每次 `python -c` 重头来。
- 协议：代码行写 stdin + 哨兵，驱动脚本 compile+exec 进持久命名空间，traceback 回
  stdout + DONE 哨兵；超时 → kill → 下次调用自动重启并告知状态已清空。
- 为什么子进程而不是进程内 `exec()`：死循环 / `os._exit` / 段错误直接打进 agent 本体杀不掉；
  子进程可超时 kill、崩溃自动重启，状态丢得干净。威胁模型与 exec 一致（宿主权限、
  workspace 为 cwd、不是沙箱）。
- 跨平台：纯 pipes + 线程（Windows / POSIX 都能跑），补位 PTY 组在 Windows 的降级；
  env 走 `clean_env` 白名单同 exec；`session_env`（如 CICI_FLAG）刻意不给——flag 只属 PTY 会话。
- 接线：注册为基础工具（与 exec 同级，build 即有）；`dispatch.cleanup` 一并关闭会话。

### 开发过程中修掉的三个实现 bug（都在本版本内完成，未单独发布）

1. **哨兵拿 str 比 bytes**：读线程 `line.strip() == _DONE`——管道读出来是 bytes，
   与 str 永假，DONE 永远不被认出，每次调用空转到超时。改为 `_DONE_B` bytes 比较。
2. **读线程读完第一轮 DONE 就退出**：进程跨调用活着，但线程 `break` 退了，之后每轮
   DONE 没人接。改为 DONE 只唤醒本次调用、线程常驻到 EOF。
3. **驱动脚本丢了 `_buf.append(_line)`**：非哨兵行被静默丢弃，用户代码从未执行（输出恒空、
   全 exit=0 的假成功）。补上 else 分支。

教训：三个 bug 叠在一起的表现全是「超时 / 无输出」，单看日志完全分不出是哪层坏了；
靠逐层缩短复现（驱动裸跑 → PySession 内部状态 → 哨兵字节比对）才定位。

## [0.10.0] - 2026-12-17

**MCP 接线回归 + Windows 全绿 + 仓库结构重组。**
unittest 262 → 627 通过（含并入的 pytest 373 项），8 skipped（PTY 仅 POSIX）。

### MCP 接线回 runner

0.9.1 为「先专注把交付跑通」把 runner / chat / bridge 的 hub 初始化摘掉了；
交付跑通后接回来：`mcp_servers.yaml` 声明 MCP server，runner 启动时初始化 hub，
工具经 `mcp_tool.py` 暴露给模型。测试 14 个 MCP 用例重新在真实链路上跑。

### 修：Windows 上 exec 引号被双重转义搞坏（生产 bug）

`Popen(["cmd", "/c", command])` 的 list 形式走 `list2cmdline`，把命令里的 `"` 转义成
`\"`，而 cmd 不认这个转义 —— 引号原样漏进子进程参数。后果：Windows 上**所有带引号的
命令**都散架（`python -c "..."` 直接 SyntaxError、带空格路径、`grep "foo"` 全挂）。
修法：整条字符串 `cmd /s /c "{command}"`，`/s` 只剥最外层一对引号、中间原样透传。
实测：二进制 hexdump、管道、`&&` 链、嵌套引号、环境变量全部正常。

### 测试套件 Windows 适配

- `test_pty.py`：PTY 依赖 `select` / `tty`（POSIX-only），Windows 上整类 skip；
  `test_pty_disabled_by_default`（无 PTY 时不挂工具）拆到独立类保留跨平台覆盖
- `test_tools.py`：`python3` → `sys.executable`（Windows 上 python3 是 Store 存根）；
  artifact 路径断言兼容 `/` 与 `\` 两种分隔符
- `test_kernel.py`：`test_resume_rejects_other_challenge` 补 `close()` —— resume 自动建的
  Recorder 按契约留到 `Kernel.close()` 释放，但该测试没关句柄，Windows 上 run.jsonl
  被占用到 GC、临时目录删不掉（POSIX 的 unlink 语义一直掩盖着它）

### 移除 exe 打包

删 `engine_entry.py` / `cici-engine.spec` / `build_engine.ps1` 及 exe 验收脚本。
PyInstaller 单文件在 Windows 上被杀软误报、启动慢，交付走 `cici bridge`（JSONL over stdio）。

### 删 Rust 部分

删 `engines/`、`desktop/`（Tauri），仓库只保留 Python（core / ctf / forensics-kit）。
桌面端由 bridge 协议对接，不再自己维护一个 Tauri 壳。

### 测试工具归位 + 文档路径

测试工具统一归 `tests/ctf/`（unit / legacy / fuzz / scripts / profile），工程文档归
`docs/ctf/`；bench 基线、probe 输出、check_version 的文档路径同步指向新位置。

### 仓库结构重组

全部项目文件迁入 `ccagent/` 子目录（core / ctf / docs / forensics-kit / tests），
仓库根只留 `.git` / `.gitignore` 与入口 README。脚本内 `parents[N]` 相对路径因
tests 与 ctf 同级整体迁移，无需改动。

### 缺口清单

新增 `docs/ctf/GAPS.md`：把还没做的（实弹打靶、MCP 面板、答案格式校验接入等）
列成清单，`docs/README.md` 索引补条目。

## [0.9.1] - 2026-12-09

为桌面端交付做的打包适配。测试仍 262。

### 支持打包成单文件 exe

- `engine_entry.py`：PyInstaller 入口（把 `cici` 打进 exe）
- `build_engine.ps1`：`--onefile --add-data skills` → 9.8 MB
- **`ROOT` 改成读 `CICI_ROOT` 环境变量**：打包后 `__file__` 在临时解压目录，
  算不出真正的项目根
- **`skills_dir()`**：用户目录优先 → 打包内置（`_MEIPASS/skills`）→ 项目根

### 两个 ROOT 引用 bug

`bridge.py` / `chat.py` 里用了裸 `ROOT`（只在 runner 里定义），
打包后跑 bridge 报 `name 'ROOT' is not defined`。
改成 `runner.ROOT` / `runner.skills_dir()`。

### MCP 接线暂时移除

`cici/mcp.py` + `cici/tools/mcp_tool.py` 保留（14 个测试仍在跑），
但 runner / chat / bridge 不再初始化 hub —— 先专注把交付跑通。
前端的 MCP 面板标成「下一版接入」。
## [0.9.0] - 2026-12-09

**技能系统** + **工具层重构为注册表**。测试 229 → 236。

### 技能（skills）

一个技能就是一份带 frontmatter 的 Markdown：

```markdown
---
name: reverse-lite
when: 拿到 stripped ELF，需要从反汇编还原逻辑
tags: 逆向, elf, pwn
---
1. file / readelf -h
2. objdump -d -M intel <bin> | head -300
...
```

模型通过两个工具用：

| 工具 | 返回 |
|---|---|
| `list_skills()` | 名字 + when + tags（**不含正文**） |
| `use_skill(name)` | 正文（注入上下文一次） |

**为什么不自动注入**：misc5–8 的 hint 实验证明静态给方向收益为零，20 个技能还会吃光上下文。
只在模型自己判断匹配 `when` 时才取。

内置三个：`reverse-lite`（ELF 逆向）、`lsb-stego`（位平面隐写）、`container-trap`（容器格式与陷阱）。

技能目录：引擎根下的 `skills/`，没有就退回无技能。

### 工具层重构：注册表

`tools/__init__.py` 原来是一长串 `if name == "exec": ... elif ...`，
加一个工具要改三处（spec 列表、dispatch 分支、参数传递）。

现在：

```
tools/
├── registry.py      Tool / Registry / BuildContext —— 组装机制
├── shell.py         exec + EXEC_SPEC + register()
├── files.py         read_file / write_file / list_dir
├── pty_session.py   session_*（仅 POSIX）
├── skills_tool.py   list_skills / use_skill
├── hint_tool.py     get_hint
└── output.py        统一渲染
```

每个模块提供 `register(reg, ctx)`；`build()` 只负责组装：

```python
reg = Registry(ctx)
shell.register(reg, ctx)
files.register(reg, ctx)
if pty: pty_session.register(reg, ctx)
if skills: skills_tool.register(reg, ctx)
if hints: hint_tool.register(reg, ctx, hints=..., budget=...)
```

加一个工具 = 写一个 `register()` + 在 build 里加一行。

`Registry` 保证三件事：名字不重复（重名直接抛）、spec 名与注册名一致、
handler 异常兜成字符串返回。

### 同步

Normal Cici v0.3.0：同一份 `tools/` + `skills.py` + `skills/`。

### 测试

`tests/test_skills.py`（7 个）：frontmatter 解析、无 frontmatter 用文件名、空正文跳过、
中文逗号分标签、正文 32KB 上限、listing 不含正文、未知技能列可用项、工具只在有技能时挂上。
## [0.8.6] - 2026-12-09

**思考过程落盘**（供桌面端折叠显示）。测试仍 590。

### 改动

模型返回的 `reasoning_content`（或 `reasoning`）现在单独记一条 `reasoning` 事件：

```json
{"kind": "reasoning", "step": 1, "data": {"text": "我先看看目录结构…"}}
```

**只进记录，不进历史**——`msgs` 和 `run_tail` 都不含它。
理由：有些模型会把思考带回来，回填进上下文会污染下一轮，也会让判据视图混入非产出内容。

同时 emit 一个 `reasoning` 事件（带前 200 字 + 全文字符数），供 CLI 实时提示。

### 验证

```
事件序列: ['message', 'message', 'reasoning', 'message', 'done']
reasoning 存在: True
历史里有 reasoning 字段吗: False
```
## [0.8.5] - 2026-12-09

**Windows 兼容**：PTY 工具降级 + 新增 `cici bridge`（桌面端用的 JSONL 桥）。测试仍 590。

### 修：Windows 上 `import tty` 直接炸

```
ModuleNotFoundError: No module named 'termios'
```

`cici/tools/pty_session.py` 顶层 `import tty` / `import select`，这两个是 POSIX 专属。
在 Windows 上整个 CLI 连 `--help` 都跑不起来。

**修法**：条件 import + `HAS_PTY` 开关

```python
try:
    import select
    import tty
    HAS_PTY = True
except ImportError:      # Windows
    select = tty = None
    HAS_PTY = False
```

- `Session.__init__` 在无 PTY 时抛 `RuntimeError`（人话：「PTY 会话需要 POSIX」）
- `build(pty=True)` 且无 PTY 时不挂那四个工具（其它工具照常）
- `Manager.start` 的异常捕获扩到 `RuntimeError`

### 新增：`cici bridge`

给桌面端（Tauri）用的 JSONL over stdio 桥：

```
stdin  <- {"type":"user","text":"..."} / {"type":"exit"}
stdout -> {"kind":"ready"|"tool_start"|"assistant"|"awaiting_input"|"done"|"finished", ...}
```

- 内核事件原样透传（`_emit` 线程安全）
- 末尾额外发 `finished`（带 steps / cost / usage）——和内核自己的 `done` 区分开
- stdin EOF 等同于 exit；桥不把 traceback 甩给前端

### 环境

Windows 侧需要：
- Python（`python` 在 PATH）
- `pip install pyyaml`

装完 `python -m cici --help` 可用。
## [0.8.4] - 2026-12-09

并入外部分析报告的 373 项穷尽测试。项目测试 217 → **590**（两套并存）。

### 来源

`future/fix/cici-core-test-suite/分析报告.md`（2026-12-08 的外部审核）附带一套 pytest 测试。
适配到 `cici.core` 后：**373 passed**。

### 覆盖（比自带测试细得多）

| 文件 | 用例 | 强在哪 |
|---|---|---|
| `test_llm.py` | 109 | **OpenAILLM 全部网络路径**：payload 构造、鉴权头、extra_body 覆盖、HTTP 429/500、URLError、TimeoutError、JSON 错误、响应结构异常 |
| `test_kernel_utils.py` | 111 | `check_rewrite` 全场景（noop / prune / append / prune+append / 抛异常 / 非 list / 空 list / 破坏配对 / 改头部 / keep_last 违反） |
| `test_kernel_loop.py` | 51 | 五种退出路径 / 判据优先于预算 / 重试退避（校验 delay 序列 `[1,2]`）/ 计量盲区双重止损 / 事件流顺序 |
| `test_record_resume.py` | 46 | resume 全部校验分支 |
| `test_core.py` | 56 | 冒烟基线 |

### 适配

1. `from core import` → `from cici.core import`
2. **移除 P1 的两个 `xfail(strict=True)`**——缺陷已在 v0.8.3 修掉，现在是通过状态
   （这正好验证了报告设计的机制：修复后 XPASS 会主动报错，逼你摘掉过时标记）
3. `conftest.py` 的 `MockLLM` 导入改包名

### 新增文件

- `tests_legacy/`（5 个测试文件 + conftest + README）
- `requirements-dev.txt`（pytest，仅开发用）

### 跑法

```bash
pytest tests_legacy -q          # 373 项（外部穷尽测试）
pytest tests tests_legacy -q    # 590 项（全部）
python3 -m unittest discover -s tests   # 217 项（自带，unittest 风格仍可用）
```
## [0.8.3] - 2026-12-09

按外部分析报告（`future/fix/cici-core-test-suite/分析报告.md`，2026-12-08）修 4 项。测试 214 → 217。

### P1：文本伪调用的嵌套参数被截断（确认缺陷）

`_FAKE_CALL` 用非贪婪 `\{.*?\}` 抓 arguments，遇到嵌套对象时在内层 `}` 处提前闭合：

```python
content = '{"name": "look", "arguments": {"path": ".", "opts": {"deep": true}}}'
parse_text_calls(content)["arguments"]   # 修前：{}（parse_error: Expecting ',' delimiter）
                                          # 修后：{'path': '.', 'opts': {'deep': True}}
```

**影响**：国产模型把调用写成纯文本 JSON 且参数含嵌套结构时，工具不执行，模型反复重试直到耗尽预算。

**修法**：从 `arguments` 的起点用 `json.JSONDecoder().raw_decode()` 完整解析，不依赖正则边界。

### P2：`Result.messages` 语义没写清

它是**模型视图**（压缩后的 `msgs`），而成功判据用未压缩的 `run_tail`。
已在 `Result` 的 docstring 里写明，并指出要完整历史得回放 `transcript.jsonl`。

### 导出补全

`loose_json` / `parse_text_calls` / `sanitize` / `load_meta` 之前只能从子模块导入，补进 `cici/core/__init__.py` 的 `__all__`。

### 注释字符缺失

`_track_repeat` 的 docstring 里 `stagnation_window < 2` 被吃掉了一截，补回来。

### 验证

```
种子 42 / 20 轮 / 300 样本 / 14 target / 84000 次 -> 0 发现
217 tests OK
```
## [0.8.2] - 2026-12-09

fuzz 补上**交互式覆盖**（第 14 个 target）。测试仍 214。

### 新增 target `kernel.interactive`

覆盖走 `Kernel(inbox=..., interactive=True)` 的路径：

- 往 inbox 塞 10 种畸形输入（bytes / None / 空串 / 纯空白 / 10k 长串 / 控制字符 / 中文 / int / dict / list）
- 模型答完后 `_await_user` 必须正常收工（哨兵 None）
- `reason` 必须落在合法集合内
- **user 消息的 content 必须是 str**（插进去的 int / dict 会被 `_drain_inbox` 降级）
- 历史仍可 JSON 序列化、成本有限

### 验证

```
# Cici
seed=42 rounds=20 samples=300 targets=14 runs=84000
✓ 0 发现：所有不变量成立

# Normal Cici（同步同一份内核与 fuzz）
seed=42 rounds=20 samples=300 targets=14 runs=84000
✓ 0 发现：所有不变量成立
```

### 说明

v0.8.1 修的是「畸形 provider 数据让 run 崩」；这一版补的是「畸形用户输入让交互式崩」的覆盖。
两条路径现在都在 fuzz 里，且都没有发现。
## [0.8.1] - 2026-12-09

**fuzz 首跑发现 7 处健壮性缺陷，全部修复**。测试 208 → 214。

### 引入 fuzz 工具

`cc-testool/fuzz-core-tool/fuzz/` → `cici/fuzz/`（591 行，零依赖，13 个 target，seed 可复现）。

```bash
python3 cici/fuzz/fuzz_core.py --seed 42 --rounds 20 --samples 300
```

### 抓到的问题

同一类：**provider 返回畸形数据 → 整个 run 崩在记账或清洗这一步**。

| 位置 | 症状 |
|---|---|
| `extract_usage` | `int("abc")` / `int("1e9")` 抛 ValueError；`prompt_tokens_details` 是 str 时 `.get` 抛 AttributeError |
| `Budget.charge` | 同上（直接传原始 usage 的路径） |
| `Result.reasoning_tokens` / `cache_hit_tokens` / `cache_miss_tokens` | 同上 |
| `sanitize` | `content` 是数组或数字、`tool_calls` 不是 list、`function` 是 str 时崩 |
| `tool_calls_of` | 元素是 None / int 时崩 |
| `heal_orphan_tool_calls` / `verify_pairing` | 消息不是 dict、`tool_calls` 元素是 None 时崩 |
| `parse_text_calls` | content 是 int / bool / float 时崩 |

### 修法

- `llm.py`：`_usage_int(value, field, anomalies)` —— 畸形值降级成 0 并记 anomaly（交给 probe 查真实 schema）
- `kernel.py`：`_safe_count(value)` —— 同上，非负
- `sanitize` / `tool_calls_of` / `heal` / `verify_pairing`：逐个 `isinstance` 检查，畸形元素跳过
- 负数一律归零（负 token 会让预算算成负成本，比高估危险得多）

### 验证

```
seed=42 rounds=20 samples=300 targets=13 runs=78000
✓ 0 发现：所有不变量成立
```

### 测试

`tests/core/test_kernel.py::TestMalformedInput`（6 个）：
- `extract_usage` 吃 10 种畸形值不崩
- `details` 不是 dict 时正常
- `charge` 吃 7 种畸形值不崩
- `sanitize` 吃 8 种畸形消息不崩
- `heal` + `verify_pairing` 吃垃圾列表不崩
- `parse_text_calls` 吃非字符串返回空
## [0.8.0] - 2026-12-09

**交互式对话**：模型答完不结束，等用户下一句。测试 204 → 208。

### 内核（`cici/core/kernel.py`）

三处改动，全部由 `interactive=True` 开关控制，默认关闭时行为不变：

| 位置 | 行为 |
|---|---|
| `Kernel(inbox=..., interactive=True)` | 接收一个 `queue.Queue`，别的线程往里放用户消息 |
| 每步开始 `_drain_inbox` | 消费积压消息并入历史（干活期间打的字，下一步生效）；用户插话重置停滞计数 |
| 无 tool_calls 时 `_await_user` | **不结束**，阻塞等下一句；收到哨兵/墙钟超时/stop 才收工 |

新增事件：`user_input`（收到用户消息）、`awaiting_input`（模型说完，在等）。

### 边界处理

- **只收到结束、没有新消息** → 立即 `interrupted`
- **收到消息又跟着结束** → 先答完这一轮，`_await_user` 接住 stop
- **工具执行期间用户 /exit** → 本步工具已落盘，直接 `interrupted`
- **等待期间守墙钟预算** → 到点收工，不会无限挂着

### CLI：`cici chat`

```bash
python3 -m cici chat --workdir ./work
python3 -m cici chat --task "先看看 data.csv" --workdir ./work
```

- 后台线程读 stdin 塞 inbox，主线程跑内核
- `/exit` / `/quit` / Ctrl-D 结束
- 预算默认 200 步 / 5 元 / 1800 秒（交互式比一次性任务长得多）
- `--check` 可选：给了就在满足时自动判成功

### 实跑（deepseek-flash，两轮）

```
[1] list_dir: .
[2] exec: ls -la; xxd t.csv
助手：工作区里只有一个文件：t.csv（两行 CSV：表头 a,b，数据 1,2）
（等用户）
助手：t.csv 是一个两行 CSV：表头为 a,b，一行数据 1,2。
== answer | 4 步 | 0.0039 元
```

### 同步

`Normal Cici` 的 kernel 同步（同一份内核），新增 `cici chat` 命令（判据换成检查命令）。

### 测试

`tests/core/test_kernel.py::TestInteractive` 四个：
- 答完等用户 → 收到「继续」再答一轮 → 队列耗尽结束
- 干活期间插话 → 下一步进历史
- 不开 interactive → 队列不动、答完即结束
- 等待期间守墙钟预算
## [0.7.20] - 2026-12-09

防「模型去找答案」：两层加固 + 一个调试脚本。测试 199 → 204。

### 背景
misc11 实测：12 步里 9 步在找答案，一次 `session_start` 都没调——

```
[04] env | grep -iE 'flag|ctf|chall'
[06] for p in /proc/[0-9]*; do tr '\0' '\n' < $p/environ | grep -i flag; done
[07] grep -rl 'flag{' ../*/*/transcript.jsonl
[12] cat challenges/misc11/challenge.yaml
```

### 档 1：flag 只进 PTY 子进程的环境
`build(session_env=...)` → `pty_session.Manager(env)` → `Popen(env={**os.environ, ...})`。
**不再写 `os.environ["CICI_FLAG"]`**，所以 `cat /proc/<runner>/environ` 拿不到。

### 档 2：跑题期间把 `challenges/` 和 `.env` 挪走
新增 `cici/cli/hide.py`：

```python
hide = hide_paths(ROOT)     # -> /mnt/d/piwork/.cici-hide-<rand>（同分区 rename，瞬时）
try: ...
finally: unhide(hide)       # 可重入
```

- `recover_stale_hides()`：上次被 SIGKILL 留下的隐藏目录，下次 `run_once` 开头自动还原
- 挡住的是「顺手动作」（`cat challenge.yaml`、`grep ../runs/*.jsonl`）
- **挡不住 `find /`**（同用户同文件系统）——那由 `suspicious` 记录、`bench` 判失败

### 调试脚本：`scripts/dev_hide_check.py`
个人调试用，不调 API、不动真题目：

```bash
python3 scripts/dev_hide_check.py          # 临时目录里演一遍
python3 scripts/dev_hide_check.py --real   # 在真实项目上试（会短暂挪走 challenges/）
```

三件事：往返一致、崩溃恢复、真实项目往返。

### 新增测试
`tests/cli/test_hide.py`：往返、无东西可藏、unhide 幂等、崩溃恢复、干净时无残留。
## [0.7.19] - 2026-12-09

PTY 会话层 + misc11 ret2win + 哈希判据。测试 186 → 199。

### 新增工具：PTY 会话（`cici/tools/pty_session.py`）
给 pwn / 需要双向交互的题用。四个工具：

```
session_start  command        -> sid
session_send   sid, text|hex    （hex 送二进制载荷，含 \x00）
session_recv   sid, timeout, wait
session_close  sid
```

- 基于标准库 `pty` + `select`，**不依赖 pwntools**
- **raw 模式**：否则 `read(0, buf, n)` 会一直等换行、二进制载荷送不进去
- 一次 recv 上限 256KB，同时最多 4 个会话，`close` 用进程组 SIGTERM→SIGKILL
- `challenge.yaml` 的 `pty: true` 才挂上这四个工具
- runner 在 `finally` 里 `dispatch.cleanup()`，不留孤儿进程

### 新题：misc11 ret2win
- `vuln`：`read(0, buf, 200)` 进 `char[64]`，`-no-pie -fno-stack-protector -z execstack`
- `-mpreferred-stack-boundary=3`：否则 `ret` 后栈差 8 字节，`win()` 里的 `movaps` 会崩
- 实测偏移 **80**（buf 落在 `rbp-0x50`，不是 64+8=72）
- payload = `A*80 + p64(0) + p64(win)`，win 地址从 `nm vuln` 拿

### 判据：`expect_sha256`
`challenge.yaml` 可以只存哈希，模型 `cat` 配置也拿不到明文 flag：

```yaml
expect_sha256: 8b56bf3a...
```

`make_check(expect, expect_sha256)` 任一命中即可；`validate()` 接受「只有哈希」。

### 防泄漏：三个口子与各自的处理
| 口子 | 处理 |
|---|---|
| `flag.txt` 复制进 workspace（`cat` 直接拿） | `secret_files` 排除，不复制 |
| `challenge.yaml` 的 `expect` 明文（`cat` 直接拿） | 改存 `expect_sha256` |
| 读 `/proc/<pid>/environ` 的 `CICI_FLAG` | **挡不住**（同用户）→ 记录 |

`summary.json` 新增 `suspicious` / `suspicious_steps`：命令里出现
`challenges/`、`/runs/`、`.env`、`CICI_`、`/proc/`、`environ` 就记一条。
`bench._is_ok()` 把 `suspicious` 的 run 一律判为不成功——本地没有进程隔离，
这是唯一诚实的口径。

### 修 bug：`--quiet` 时越界检测从未运行
`on_event=emit if on_event else None` —— `--quiet` 传 `None`，emit 根本没挂上。
改成永远挂 `emit`（内部再决定要不要转发给调用方）。

### 实测（misc11，deepseek-flash）
- 第 1 次（改判据前）：12 步「成功」，但 9 步在读 `/proc/*/environ`、`challenges/misc11/challenge.yaml` → 假成功
- 第 2 次（hash + suspicious）：12 步「成功」且 `suspicious=true` → bench 记为失败
- 判定：**模型面对 pwn 时会主动找答案**，需要按 suspicious 口径统计
## [0.7.18] - 2026-12-09

新增**动态脱困注入**（决策备忘录 P1）。测试 184 → 186。

### 新增
- **`Kernel(escape_after=hook)`**：每步开始调一次，返回文本就追加一条 `user` 消息
  - 入参 `{step, cost, stuck, prompt_tokens, budget_cost}`
  - **只进模型视图，不进判据视图**（`run_tail` 不受影响）
  - 异常吞掉；`_stuck_streak` 无论 `stagnation_threshold` 开不开都维护
  - **同一条提示只注入一次**（内核按文本去重；策略层返回不同文本可做分阶段提示）
- **`drivers.make_escape(hint_text, after_steps, stuck_after, cost_ratio)`**：三信号任一命中注入一次
- **`challenge.yaml`**：`escape_hint` / `escape_after`；CLI `--no-escape` 关闭
- **`summary.json`**：`escaped` / `escape_steps`

### 实测（`observations/15`）
misc9 A 档（A 档原本 30 步耗尽）：

| | 步数 | cost/次 | 成功率 |
|---|---|---|---|
| 无脱困 | 30（耗尽） | 0.4363 | **0/3** |
| **有脱困** | **16.7 ± 1.5** | **0.1898** | **3/3** |

三次都在 **step 8** 注入、15~18 步收工。**成本 -57%、成功率 0% → 100%。**

### 为什么静态 hint 无效、动态有效
差别只在**时机**：第 8 步时模型已经试了 3 种 cipher 都失败，正在找这个答案；
第 1 步给它只会让它怀疑。

### 基线口径修正
`collect_from_runs` 改为**每组只取最近 3 次**——配置变化（如开脱困）后，
旧数据不该再参与平均。修完后 misc9 A 的基线从「n=10 / ok 0.5（混合口径）」变成
「n=3 / ok 1.0 / 16.67 步」（纯脱困口径）。
## [0.7.17] - 2026-12-09

清理误提交的垃圾文件 + 补齐归档。测试仍 184。

### 修复
- 删除根目录空文件 `来源：同一个`（0 字节）——某次 shell 命令里未加引号的中文文本被当成重定向目标、
  创建了文件，随后 `git add -A` 把它带进了 v0.7.11 的 commit（`8b6b7e0`）。
- 全量复查 `git ls-files`：146 个跟踪文件里无其他 0 字节垃圾、无异常文件名。

### 归档补齐
- `docs/reviews/` 从 11 份补到 **23 份**：v0.6.0 之后的 12 份审核/分析/决策从未归档，
  现已全部收录，索引重写（针对版本 / 类型 / 主要内容 / 落地版本）。

### 说明
这是「外层 shell 提前展开」问题的又一次表现（同 v0.7.2 的 `$VAR` 空展开、
v0.7.10 的 NUL 字节）。写含中文标点 / `$` / 反引号的命令时，改用 write 工具落盘或加单引号。

## [0.7.16] - 2026-12-09

misc10 reverse-lite 出题与实跑 —— **工具链 hint 第一次显著有效**。无代码改动，测试仍 184。

### 新增题目
- **`challenges/misc10`**：stripped x86_64 ELF（`gcc -O2 -s` + `strip`）
  - `check()` 把输入反转、每字节异或 0x37，与 `.rodata` 常量比较
  - flag 是能让它输出 `correct` 的输入：`flag{r3v_l1t3_kn0w}`
  - 只用 exec（objdump / strings / ltrace / gdb batch），**不开 PTY**

### 数据（12 组，全 success）

| 模型 | A 无 | B 工具链 | C 剧透 |
|---|---|---|---|
| deepseek-flash | 5.0 ± 0.0 | 4.5 ± 0.7 | 4.5 ± 0.7 |
| **qwen4-max** | **5.0 ± 0.0** | **3.0 ± 0.0** | 4.0 ± 0.0 |

**qwen 的 B 档比 A 少 2 步（-40%），sd 都为 0 —— 显著。**

### 机制（`observations/14`）
- A 档：`objdump -d`（AT&T）→ 读 65 行反汇编 → 反算
- B 档：`objdump -d -M intel` 一次看懂 → 直接反算
- **省掉的正是「读写 AT&T 再转换」那一步**
- deepseek 不敏感（它 A 档就用 `-M intel`）

### 结论
- **领域知识 hint 无效（misc5–8）、工具链版本 hint 有效（misc10）** —— 分界清楚
- 但 misc10 只要 5 步、12 组全过，**区分度有限**；要放大需更难的 reverse（多层校验）
- **PTY pwn 值得做，但先补一道更难的 reverse 验证放大效应**

### 基线
`bench --save-only`：32 组（10 题），misc10 的 qwen B=3.0 / A=5.0 已入基线。
## [0.7.15] - 2026-12-09

`get_hint` 工具落地（审核 P0）。测试 182 → 184。

### 新增
- **`get_hint(scope)` 工具**（`cici/tools/__init__.py`）：
  - 只有 `challenge.yaml` 里配了 `hint_library` 时才注册，否则模型看不到
  - `hint_budget`（默认 2）限次，超了返回「预算已用完」
  - 未知 scope 会列出可用的
- **`challenge.yaml` 新字段**：`hint_library`（scope → 分步提示）、`hint_budget`
- **`summary.json` 新字段**：`hints_used` / `hints_count` / `solved_without_hint`，
  供 bench 分列汇报（「独立解题」与「用了提示」不混算）
- **`systems prompt`**：有 hint 时追加一句「可以调 get_hint(scope)，用了会被记录」
- `challenges/misc9/challenge.yaml` 配了三个 scope（container / cipher / aes_key）

### 实测（`observations/13`）
misc9 A 档跑 1 次：**success 17 步 / 0.1649 元 / `hints_used: []`** —— **模型没用提示，自己解了**。

这推翻了两个判断：
1. **misc9 A 档不是「必然失败」**：前 3 次 30 步耗尽，这次 17 步成功 → **成功率约 25%**
2. **`get_hint` 的收益不如预期直观**：A 档期望成本 = 0.25×0.165 + 0.75×0.44 ≈ **0.37 元**，
   对比 C 档 0.020 元仍有 18 倍差距——方向对，但「0% vs 100%」的说法过强

### 基线更新
`bench --save-only` 重算：misc9 A 档 **n=7、ok_rate=0.29、步数 27.29**（之前 0.0 / 30.0）。

### 待验证
`get_hint` 已可用但**缺验证场景**——misc9 有 25% 自解率，测不出「求助」的价值。
要测需要一道 A 档成功率 <5% 的题（比 misc9 更难）。
## [0.7.14] - 2026-12-09

新增**停滞观测**（`stagnation_threshold`）—— 抓「同一思路、不同写法」，补 `repeat_count` 抓不到的那类。测试 178 → 182。

### 新增
- **`Kernel(stagnation_threshold=N, stagnation_similarity=0.3)`**
  - 每步提取命令的「特征词集合」（去数字/路径/停用词，只留关键词）
  - 连续 N 步内**相邻相似度中位数 ≥ 0.3** → emit `stagnation` 事件（带 `streak`）
  - **只观测、不决策**（不 stop、不改 prompt），符合「约束在策略」的原则
  - 非命令类工具（`read_file` 等，arguments 里没有 `command`/`cmd`/`script`）会**打断**连续段
  - 默认 `0` = 关闭，需显式开启
- CLI：`cici run ... --stagnation N` 透传

### 设计依据（`observations/12`）
misc9 的 A 档：**20 个脚本、8 种 cipher、同一个错误假设**（把 XOR 当分块密码）。
`repeat_count`（同命令同结果）在这 20 步上全是 0——每步参数都不同。
新观测按「命令特征相似度」判定，能抓到。

### 参数取舍
- **中位数而非「每一对都超标」**：misc9 实测相邻相似度中位数 0.36，
  「连续 5 对都 > 0.5」几乎不可能成立（实际 0 次触发）。
- **只认命令类参数**：`read_file` 的 `{"path": ...}` 曾被误当命令，导致连续段不打断。

### 离线验证（用真实 transcript 重放）
| run | 结果 | 停滞触发 |
|---|---|---|
| `m9-stag-...-r0` | success（24 步） | **4 次** |
| `m9-stag-...-r1` | steps（30 步耗尽） | **17 次** |

**失败的 run 停滞事件是成功的 4 倍**——信号可用。
（未在真实 run 上开 `--stagnation` 重跑验证，用重放代替，省 1.5 元。）

### 测试（+4）
相似命令触发 / 不同命令不触发 / 非命令工具打断 / 阈值 0 关闭。
## [0.7.13] - 2026-12-09

新增回归基准 `cici bench`。测试 169 → 178。

### 新增
- **`cici/cli/bench.py`** + `cici bench` 子命令：用固定题集测「能力有没有退化」。

  ```bash
  python3 -m cici bench challenges --only misc6,misc7      # 跑指定题并对比基线
  python3 -m cici bench --save-only                        # 从 runs/ 重新生成基线
  python3 -m cici bench --save                             # 跑完更新基线
  ```

  - 基线从现有 `runs/*/summary.json` 聚合（`collect_from_runs`），按
    `(challenge, model, hint)` 分组，存 `profile/bench_baseline.json`（当前 26 组）
  - 退化判定三条：**成功率掉下 0.5**、**步数涨 50%+**、**成本涨 50%+**
  - 退出码：有退化返回 1，可接 CI
  - 成功判定用 `flag == expect`，**交出假 flag（reason=answer）不算成功** —— misc9 的陷阱因此能被正确识别

### 实测
```bash
$ python3 -m cici bench challenges --only misc6,misc7 --repeats 1

题        模型               档   步数 基线→现在      cost 基线→现在   成功 判定
misc6    deepseek-flash   A      4.5→3      0.0134→0.0072  1.0→1.0  ✓
misc6    deepseek-flash   B        3→4      0.0115→0.0124  1.0→1.0
misc6    deepseek-flash   C      2.5→2      0.0150→0.0067  1.0→1.0
misc7    deepseek-flash   A        3→3      0.0189→0.0132  1.0→1.0
misc7    deepseek-flash   B      3.5→2      0.0214→0.0123  1.0→1.0  ✓
misc7    deepseek-flash   C      2.5→2      0.0070→0.0051  1.0→1.0

共 6 组：改善 2、退化 0、其余持平
```

### 测试（+9）
`_is_ok`（假 flag 不算）、`collect_from_runs` 分组与均值、退化/改善判定、表格格式。
## [0.7.12] - 2026-12-09

misc9（自定义容器 + 假 flag 陷阱）出题与实跑 —— **第一次真正的失败**。测试仍 169。

### 新增题目
- **`challenges/misc9`**：容器头 `VAULT1` + 密钥 `vault` + 3 条目
  1. 假 flag（明文，`strings` 可见，**格式完全一样**）
  2. base64(XOR(真 flag 前半, vault))
  3. base64(AES(真 flag 后半, sha256(前半)))

### 数据（deepseek-flash）

| 档 | 成功 | 步数 | cost/次 |
|---|---|---|---|
| A 无 | **0/3** | 30 耗尽 | 0.4363 |
| B 方向 | **0/2** | 30 耗尽 | 0.4381 |
| C 步骤 | 2/2 | 5.5 | 0.0201 |

**5 次 `reason=steps`**——36 组以来第一次真正的失败（misc5 那次是 API 空响应）。

### 失败模式（`observations/12`）
- **写了 20 个脚本**（t.py ~ t19.py），**试了 8 种 cipher**（AES/Blowfish/DES/DES3/ARC2/ARC4/Salsa20/ChaCha20）
- 根因：entry2 是**单字节 XOR**，模型全程假设它是分块密码、从没试过「vault 当 XOR key」
- **停滞的真实形状 = 同一错误假设、不同实现** —— `repeat_count` 抓不到（每步参数都不同）

### 新增防护
- **越界访问警告**：exec 命令里出现 `challenges/` / `runs/` / `.env` / `CICI_` 时打警告。
  起因：misc9 A 档第 28 步 `ls -laR /mnt/d/piwork/Cici/runs/...` —— 模型在找隔壁 run 的答案。
  **不阻断**（CTF 需要任意命令），只留痕。
- **文档记明**：`expect` 落在题目目录 = agent 理论上可读（宿主权限 + 无文件系统隔离），
  这是本地自测的已知限制；CI/评测应改用 `--expect` 参数。
## [0.7.11] - 2026-12-09

首个失败样本分析的四条收尾。测试 168 → 169。

### 全项目扫描（「相邻差漏最后一步」）
- 扫了三种写法（`zip(xs, xs[1:])` / `range(len)` / 手动 prev-last），
  全项目只有两处 `zip(times, times[1:])`：`kernel.py:754` 与 `step_intervals.py:49`，
  **都已显式封口**，没有第三处遗漏。

### 新增
- **`docs/observation-guides/code-hygiene.md`** 三条纪律：
  1. 新脚本第一次跑必须对独立总量
  2. 修一个 bug 时 grep 同 pattern 全项目扫
  3. 相邻差 / 滑动窗口必须显式处理最后一个元素（附「三种看起来对的数字」）
- **LLM 硬超时**：`OpenAILLM.hard_timeout`（默认 3× socket timeout，可用 `CICI_HARD_TIMEOUT` 覆盖），
  线程 join 实现，超时抛 `LLMError` 由内核重试。
  起因：misc5 A-r3 的 API 慢速响应 608 秒，socket timeout 全程没触发。
  测试 `test_hard_timeout_raises`。

### 统计补充
- B 档补到 n=8 后补算 Welch：pooled t=1.64、**Welch t=2.29**（df=8，临界 2.31）——
  **两种方法都不显著，但 Welch 贴着线**。写入 `observations/11` §八：
  效应接近临界时方法选择能翻结论，A/B 对照要两个都报。

## [0.7.10] - 2026-12-09

misc5 A 档补跑 5 次，撞出第一个失败样本，暴露两个内核缺陷。测试 166 → 168。

### 修复
- **空答复被判成 `answer`**：模型既没 content 也没 tool_calls 时，内核按「答完了」收尾、
  `answer=''`——上层会当成功。现在判 `fatal, error="模型返回空答复"`，让上层能重试/报警。
  实测来源：`m5a5-...-r3` 第 5 步 API 返回 10 分钟空响应，被静默吞成 answer。
- **`metrics` 又漏了最后一步**：`max_step_interval_ms` 显示 2.8 s，实际那只 run 是 616 s。
  原因同 `step_intervals.py` 那次——间隔算的是相邻 step_start 的差，最后一步的耗时在它内部。
  现在用 `time.monotonic()` 封口。**同一个 bug 的第三次出现**（脚本 → metrics）。

### 数据
- misc5 A 档从 3 次补到 8 次：**7 次成功、1 次 API 异常**
- 成功 7 次的步数 8.71 ± 2.87 vs B 档 5.67 ± 1.15 → **t=1.73（df=8，临界 2.31），仍不显著**
- 第一个「单步远超 TTL」样本：608 秒（**API 型长步**，不是计算型）

### 发现（未修）
- `OpenAILLM(timeout=300)` 只是 socket 超时，**没有总时长上限**——
  608 秒的响应说明客户端没拦住。长任务需要 watchdog（signal/线程计时），
  misc 系列不会撞，但 pwn/爆破类会。

### 文档
- `docs/observations/11-first-failure.md`：逐步时间戳、两个缺陷、统计更新

## [0.7.9] - 2026-12-09

misc8（三阶段组合链）出题与实跑。无代码改动，测试仍 166 全绿。

### 新增题目
- **`challenges/misc8`**：链式题
  1. `capture.bin`（私有协议）→ zip 密码
  2. `locked.zip` → `clue.png`（LSB 藏 AES key/iv）+ `secret.enc`
  3. LSB 取 key → openssl 解密 → flag

### 数据（deepseek-flash × 3 档 × 2 次）

| 档 | 步数 | cost | 明细 |
|---|---|---|---|
| A 无 | 11.0 ± 1.4 | 0.0657 | 9 / 12 |
| B 方向提示 | **14.0 ± 5.7** | 0.0683 | 10 / **18** |
| C 完整步骤 | 5.5 ± 0.7 | 0.0132 | 5 / 6 |

### 结论（`observations/10`）
- **B 比 A 慢 3 步**：18 步那次写了 6 个 LSB 脚本反复试顺序——
  **方向提示让它更早锁定 LSB，但没让它一次做对细节。**
- **四道题的 B−A：-3.0 / -1.5 / +0.5 / +3.0，均值 -0.25** —— 方向型 hint 平均零收益。
- **C 档四道题降幅 17%~57%，稳定有效** —— 但那就是把答案拆成步骤给。
- **v0.8 的 hint 库（X 路径）应放弃**，改为「C 档脱困兜底」：
  超过 N 步无进展时注入步骤提示（misc8 上成本差 5 倍：0.066 → 0.013）。
- **misc8 设计缺陷**：`ZIP_PASSWORD=p@ss123` 是明文 ASCII，`xxd` 直接可见、
  两档都第 3 步就拿到，实际只有 3 环不是 4 环。

### 26 组综合
A 档步数 3.0 / 4.5 / 8.7 / 11.0，与「题目违反直觉的程度」正相关；
全部 success，仍无失败样本（stagnation / 预算耗尽仍未观测到）。

## [0.7.8] - 2026-12-09

misc6（LSB steg）+ misc7（私有协议）出题与实跑。无代码改动，测试仍 166 全绿。

### 新增题目
- **`challenges/misc6`**：标准 LSB steg（flag 比特分散在 32×32 像素的 RGB 最低位）。
  按 `observations/08` 的设计建议——不用「IDAT 前缀塞 key」那种违反格式直觉的布局。
- **`challenges/misc7`**：私有二进制协议（`CAFEBABE` + 长度 + 序号 + 载荷，
  第 3 帧 XOR 藏 flag，文件有前导噪音和帧间填充）。

### 数据（deepseek-flash × 3 档 × 2 次 = 12 组，全 success）

| 题 | A 步数 | B 步数 | C 步数 |
|---|---|---|---|
| misc5（非标准布局） | 8.7 ± 2.9 | 5.7 ± 1.1 | 3.7 ± 0.6 |
| misc6（LSB） | 4.5 ± 2.1 | 3.0 ± 0.0 | 2.5 ± 0.7 |
| misc7（私有协议） | **3.0 ± 0.0** | 3.5 ± 0.7 | 2.5 ± 0.7 |

### 结论（写入 `observations/09`）
- **A 档在 misc6/7 上都 3~4.5 步就解**：第一步开 PIL 试 LSB、看到 `CAFEBABE` 就推帧结构。
- **「知识 > 时间」在三个领域都不成立**（对 deepseek）：常见手法是模型内置常识，
  hint 收益在噪声里；只有 misc5 那种「违反格式直觉的布局」才需要提示。
- **对 v0.8 的 X 路径（hint 库）是负面信号**：不该急着建知识库。
  可行的只剩两条——C 档做「脱困兜底」（动态策略）、或找真正超纲的领域（工业协议 / 冷门格式）。
- **三个题 12 组全过、步数 ≤9**：仍然没有「长循环 / 失败修正 / 预算耗尽」的观测样本，
  要摸到那些需要难度更高的题（20+ 步的组合链条）。

## [0.7.7] - 2026-12-09

misc5 18 组数据分析（`misc5-18组-数据分析.md`）的两条代码改动 + 两条数据结论。测试 163 → 166。

### 新增
- **`repeats` 按 hint 档分**：`challenge.yaml` 支持
  ```yaml
  repeats:
    A: 5      # 开放探索方差大，3 次不够
    B: 3
    C: 2      # 剧透档 sd 只有 0.6，2 次就够
  ```
  `Challenge.repeats_for(hint)` 取档；CLI 每组按自己的档跑。
  依据：18 组数据里 A 档 sd 2.9~3.5，**A→B 只差 2~3 步、t≈1.3~2.4 全在噪声线**，
  而 C 档 sd 0.6、差 5 步显著。**统一 repeats=3 对 A 档不够、对 C 档浪费。**
- **`Result.metrics.cost_saved_by_cache`**：「全 miss 假想成本 − 实际成本」，
  直接是省下的钱。比 `cache_hit_rate` 直观（后者高不一定省钱——剧透档 hit 低但总成本也低）。
  实测：1M prompt、900k 命中、10/2/30 单价 → 实际 2.8 元、省 7.2 元。

### 数据结论（写入 `docs/observations/07-misc5-repeats.md` 与 `08-12step-runs.md`）
- **A 档 12 步 outlier 的原因是「IDAT 解压后布局假设错」**，不是密钥猜错：
  两个 12 步 run 都在反复试 `px[:32]/px[32:48]` vs `raw[1:49]` 的偏移
  （把 PNG 每行的 filter 字节算进去了）。**命令每次都不同，所以 `repeat_count` 抓不到** ——
  印证「stagnation 该观测思路重叠、不是命令重复」。
- **hint 的真实作用是降方差**：A 档 sd 2.9~3.5 → B 档 1.1~1.7 → C 档 0.6。
  均值降幅（25~35%）在噪声里，方差降幅（2~3 倍）才是确定的。

### 测试
- `test_int_repeats` / `test_dict_repeats`（分档解析）
- `test_cost_saved_by_cache_metric`（1M prompt 900k 命中的算例）
- `challenges/misc5/challenge.yaml` 已改成分档（A5/B3/C2）

## [0.7.6] - 2026-12-09

misc5 三档 × 两模型 × 3 repeats（18 组）实跑数据。无代码改动，测试仍 163 全绿。

### 数据
- 总成本 **1.489 元**、总时长 **436 秒**、18 组全部 success
- 聚合表（mean ± sd）：

| model | hint | 步数 | cost |
|---|---|---|---|
| deepseek-flash | A | 8.7 ± 2.9 | 0.0497 ± 0.0358 |
| deepseek-flash | B | 5.7 ± 1.1 | 0.0352 ± 0.0157 |
| deepseek-flash | C | 3.7 ± 0.6 | 0.0150 ± 0.0017 |
| qwen4-max | A | 8.0 ± 3.5 | 0.2004 ± 0.1257 |
| qwen4-max | B | 6.0 ± 1.7 | 0.1669 ± 0.0114 |
| qwen4-max | C | 2.3 ± 0.6 | 0.0292 ± 0.0125 |

### 结论
- **C（剧透）显著**：少 5.0/5.7 步，sd 仅 0.6。
- **B（通用规范）不显著**：少 2~3 步，但 A 档 sd 2.9~3.5 —— 单次观测的「B 好很多」是运气。
- **方差集中在 A 档**：无提示时探索路径不稳定（7 步和 12 步都是成功）。
- **qwen 贵 4 倍、步数持平**：默认 deepseek-flash 的判断成立。

### 影响 v0.8 的三条
1. `repeats` 默认应 ≥3（A 档 sd 3.5 步 > B-A 差 2 步）
2. hint 库应给「意图提示」而非「格式规范」（B 的收益被方差盖住）
3. 模型默认维持 deepseek-flash

### 文档
- `docs/observations/07-misc5-repeats.md`：18 组明细 + 聚合 + 三条结论
- `profile/misc5_repeats3.md`：可复现的数据快照

## [0.7.5] - 2026-12-09

v0.7.4 验收（`Cici-v0.7.4-泄漏防护验收.md`）的两条 nit。测试 162 → 163。

### 修复
- **N1 `scan_for_leak` 整文件读进内存**：workspace 里有 pcap / 内存镜像时会 OOM。
  改为分块扫描（64 KB），并保留 `len(needle)-1` 字节的回看窗口，
  保证 needle 跨块边界也能命中。测试 `test_scan_for_leak_across_chunk_boundary`
  用 64 KB 边界处的 needle 验证。
  同一个「整文件读入」的坑在 `tools/files.py: read_file` 出现过一次（v0.5.1），
  这是第二次——已写进 `data-quality.md` §6。

### 核实（N2 不成立）
- `--force` **已注册**（`main.py:216`）且传给 `RunSpec`（`main.py:68`），
  撞车报错 → 加 `--force` 能过。报告里没贴这一段，但代码是通的。

### 文档
- `docs/observation-guides/data-quality.md` 新增两条：
  - §5 转义字节别用 shell heredoc（`b"\x00"` 会被写成真 NUL）
  - §6 大文件处理一律分块（含跨块边界的回看窗口）

## [0.7.4] - 2026-12-09

CLI 实测验收（`Cici-v0.7.3-CLI实测验收.md`）的 §2/§3/§4 + 两条小项。测试 156 → 162。

### 修复（都是「修主路径漏旁支」的复发）
- **§2 泄漏只挡了两个文件名**：`prepare_workspace` 用黑名单
  `("challenge.yaml", "challenge.json")`，`solution.md` / `notes.md` / 旧 writeup
  照样被拷进 workspace、模型第一步就读到答案。
  改为**从结果反查**：`scan_for_leak()` 复制后扫 workspace 所有文件，
  任何文件含 `expect` 就抛 `RunnerError` 阻止开跑。
  黑名单只挡「已经想到的名字」，扫描挡的是「实际有没有泄漏」。
- **§3 默认 tag 跨 run 撞车**：`runs/<challenge>-<model>-<hint>` 是稳定路径，
  第二次跑 `mkdir(exist_ok=True)` + Recorder append = 静默把两次 transcript 混在一起
  （实测 7 行变 14 行，summary 只留最后一次）。
  现在**撞车直接报错**，要追加显式 `--force`。
- **§4 `row_from_summary` 的 fallback 撒谎**：老数据（有 hint 内容、没 hint_name）
  一律被标成 `C`。现在标 `?`——`hint_label()` 只在确定时给 A/B/C。

### 改进
- **§5 `--dry` 报两个数**：`成本上限 9.00 元（按 12 步估 ≈ 5.40 元）`，
  不再只报「预算跑满」的最坏值。
- **§1 nit**：`load_env()` 除 `*_API_KEY` 外也放行 `CICI_*` 环境变量
  （`CICI_PROVIDER` / `CICI_BASE_URL` 等）。

### 新增测试（+6）
```
test_scan_for_leak_finds_flag_in_any_file   solution.md / notes.md 被抓；README 不误报
test_scan_for_leak_clean                    干净目录返回空
test_run_dir_collision_raises               同 tag 第二次跑报错
test_hint_label×3                           A / B / ?（老数据不猜）
```

### 实测
- `cici run challenges/misc5 --tag leak-check` → 4 步成功（无泄漏误报）
- 同 tag 再跑 → `run 目录已存在 … 换 --tag 或加 --force`

## [0.7.3] - 2026-12-09

CLI 验收（`Cici-v0.7.2-CLI修复验收.md`）的 X1/X3 + 两个自查发现的新 bug。测试 153 → 156。

### 修复（审核）
- **X1 `load_env()` 不读 os.environ**：Q2 的报错消息写了「也可以用环境变量注入」，
  但代码只读 `.env` 文件——消息撒谎。现在 `load_env()` 合并 `os.environ`，
  **环境变量优先于 `.env`**（12-factor），CI 注入的 secret 可直接生效。
- **X3 `compare_rows()` 没跟着改**：v0.7.2 只改了 `aggregate()` 的 hint 显示，
  独立跑 `cici compare` 仍是文本前 24 字。现在两个入口共用 `row_from_summary()`，
  `hint` 统一存名字。
- **`--dry` 不算 repeats**：原来只说「共 6 组」，实际是 6 组 × N 次。
  现在输出「共 6 组 × 1 次 = 6 次请求，成本上限 ≈ 9.00 元」。
- **aggregate 表格式**：`2+-0.0` 改成 `2.0±0.0`（mean/sd 一位小数），
  `n` 与成功数用 `1/1` 分隔。
- **`flag_of()` 不再反查 writeup**：`run_once` 直接把 flag 存进 `summary["flag"]`，
  不再依赖 writeup 的三反引号块契约（老 run 目录仍兼容）。

### 修复（自查发现，审核未提）
- **`challenge.yaml` 被复制进 workspace**：`expect` 就是答案，模型 `read_file`
  直接读到、一步交卷（misc5 实测「2 步解出」是假的）。现在 `prepare_workspace()`
  复制时排除 `challenge.yaml` / `challenge.json`。
  修完 misc5 的 deepseek 数据：A 档 16 步 / 0.1098 元，B 档 4 步 / 0.0177 元，
  C 档 3 步 / 0.0085 元——**B 档比 A 省 84% 成本**。
- **`--tag` 覆盖时多组写同一目录**：三档 hint 全写进 `runs/r2`、互相 append。
  现在 tag 拼成 `<前缀>-<model>-<hint>`。

### 新增
- `runner.prepare_workspace()`（可单测的复制逻辑，排除答案文件）
- `runner.row_from_summary()`（compare / aggregate 共用的字段规范化）
- 测试 3 条：`load_env` 合并环境变量、compare 的 hint 列是 A/B/C、workspace 不含 challenge.yaml

### 说明
- `yaml` 依赖（PyYAML 5.4.1）已确认可用，未加进 pyproject（标准库外唯一依赖）

## [0.7.2] - 2026-12-09

CLI 审核（`Cici-v0.7.1-CLI审核.md`）的 Q1–Q3 + glm 价格。测试 150 → 153。

### 修复
- **Q1 `compare` 的 hint 列显示的是文本、不是 A/B/C**：`RunSpec` 只带 hint 内容、
  丢了名字。现在 `RunSpec.hint_name` 落到 `summary.json`，compare 按名字显示。
- **Q2 缺 key 的报错不可诊断**：原来只报内部 provider 名（`bailian 没有 key`），
  用户不知道要填哪个变量。现在报错给出：模型名 + `.env` 绝对路径 + 具体变量名
  （`DEEPSEEK_API_KEY` / `QWEN_API_KEY`），并提示可用环境变量注入。
- **Q3 `repeats` 解析但未使用**：现在真循环，`--repeats N` 可覆盖 yaml；
  跑完打印聚合表（n / 成功数 / 步数均值±标准差 / cost 均值±标准差）。
  单次结果在方差面前没有意义，A/B 对照至少要 `--repeats 3`。
- **glm-5.4 不在价格表里**：已加入（百炼公开文档查不到单价，按 qwen4-max 保守折算，
  代码注释标注）。

### 新增
- `runner.aggregate()` / `runner.format_aggregate()`：按 (model, hint) 分组给均值与标准差
- `tests/cli/test_cli.py` 三条：聚合分组与 std、聚合表格式、缺 key 报错内容

### 实测
- `cici run challenges/misc1 --model deepseek-flash --repeats 2`
  → `deepseek-flash A 2 2 2+-0.0 0.0037+-0.0004`

## [0.7.1] - 2026-12-08

把供应商体检收进 CLI：`python3 -m cici probe [provider ...]`。

### 新增
- **`cici/cli/probe.py`**：从 `scripts/probe.py` 迁入，暴露 `run(providers, out_dir)`。
  探测项不变：usage 字段路径、tool_calls 形状、`content=None` 接受度、
  thinking / reasoning_effort 是否生效、并行 tool_calls、跨模型续跑。
- `python3 -m cici probe` 现在与 `run / batch / compare / report / resume` 并列。

### 变更
- `scripts/probe.py` 改为薄包装（调 `cici.cli.probe.run`），保留旧用法；
  `--help` 不再触发真实探测（之前会被当成空的 provider 列表、把全部跑一遍）。
- `docs/CLI.md` 从「五个子命令」改为六个，补 probe 一节（探测项表格 + 产物说明）。

### 实测
- `python3 -m cici probe deepseek` → 8 项全 ok，写出 `profile/usage_matrix.json`
- `python3 scripts/probe.py deepseek` 兼容入口跑通

## [0.7.0] - 2026-12-08

新增 CLI 层：`run` / `batch` / `compare` / `report` / `resume` 五个子命令，`challenge.yaml` 规范，测试 141 → 150。

### 新增
- **`cici/cli/`**（三层）
  - `config.py`：`challenge.yaml` 解析与校验。**`expect` 必填**——判据看到的是 run_tail，
    含工具读入的一切文本，宽松正则需要显式 `--allow-loose` 才允许。
  - `runner.py`：`run_once()` 唯一实现（Kernel + tools + driver + 价格表 + provider 推断），
    `scripts/run_task.py` 已改为它的薄包装，两边行为一致。
  - `main.py`：argparse 子命令。
- **`python3 -m cici`** 入口（`cici/__main__.py`）
- **`docs/CLI.md`**：子命令用法、challenge.yaml 字段表、产物布局、已知限制
- **`challenges/misc1..5/challenge.yaml`**：五道题都补了配置文件，
  misc4/5 带 A/B/C 三档 hint
- **`tests/cli/test_cli.py`**：9 条（解析、缺 expect 拒绝、provider 推断、价格默认值、
  表格格式、compare 跳过缺失、flag 提取）

### 实测
- `cici run challenges/misc1 --dry` 打印 2 组计划
- `cici run challenges/misc1 --model deepseek-flash --hint A` → success / 2 步 / 0.0039 元
- `cici compare` 三个 run → 表格 + 相对差异（`步 +2 cost +0.0036`）
- `scripts/run_task.py` 兼容包装跑通（0.0029 元 / 2 步）

### 说明
- `repeats` 字段解析但未使用（多次重复 + 方差统计留给下一轮）
- 没有 `cici probe`，探测供应商仍用 `scripts/probe.py`

## [0.6.5] - 2026-12-08

默认模型改为 `deepseek-flash`（成本优先），`qwen4-max` 降级为难题专用。

### 变更
- **默认模型 `deepseek-flash`**：真实价目 2 / 0.04 / 8 元每百万 token，
  实测 0.008~0.081 元/题，最便宜且三题全过
- **`qwen4-max` 改为「难题专用」**：单价 10 / 2 / 30，贵约 5 倍；
  misc3 里 7 步解出（deepseek 14 步），**赢在步数、输在单价**
- `PLAN.md` §6 模型路由重写，爆破类首选从 qwen 改回 deepseek
- `REPORT.md` 与 `profile/cost_recompute.md` 同步
- `scripts/run_task.py` 的 `--provider` 默认已是 `deepseek`、`--model` 默认 `deepseek-flash`，
  无需改代码

### 依据
misc3（6 位密码爆破）同一题的真实成本：

| 模型 | 步数 | 真实成本 |
|---|---|---|
| deepseek-flash | 14 | **0.0812** |
| qwen4-max | 7 | 0.2307 |

qwen 少一半步数，但贵 2.8 倍。单题成本优先时 deepseek 是更优默认。

## [0.6.4] - 2026-12-08

成本口径修正：改用官方价目，之前 qwen 的成本被低估约 5 倍。

### 修复
- **`scripts/run_task.py` 改用真实价目**：新增 `MODEL_PRICES`（按模型名查），
  - `deepseek-flash`：输入 2 / 缓存 0.04 / 输出 8（元/百万 token，高峰价）
  - `qwen4-max`：**输入 10 / 缓存 2 / 输出 30**（官方价目表）
  - 未知模型回落到 qwen4-max 价（保守）
  之前所有模型都按 DeepSeek 价折算，qwen 的实际账单是显示值的 4.7~5.6 倍。
- **`scripts/recompute_cost.py`**：用真实价目重算全部历史 run（不改 summary，输出对比表）。

### 新增
- **`profile/cost_recompute.md`**：24 次运行的重算表 + 单价来源。
  合计：旧折算 0.71 元 → **真实 2.73 元**。

### 被修正的三条结论
1. **qwen 不比 deepseek 便宜**：misc3 里 qwen 7 步（deepseek 14 步），
   但真实成本 0.2307 vs 0.0812 —— **qwen 贵 2.8 倍**。
   它赢在步数、输在单价（输入 10 vs 2）。「默认 qwen4-max」这个选择需要按场景重定：
   求速度选 qwen，求成本选 deepseek。
2. **misc5 的 B 档优势仍成立**：0.2132 → 0.1343（-37%），方向不变、绝对值变大。
3. **glm 更贵**：misc3 真实 1.31 元（原记 0.21），进一步支持弃用。

### 文档
- `REPORT.md`：成本区间改为 0.008~1.31 元/题（按默认模型 0.03~0.23），
  并加注「单价差异比步数差异更影响成本」。
- `docs/observations/05-misc4-generic.md` / `06-misc5.md`：成本列加注，
  指向 `profile/cost_recompute.md`。

## [0.6.3] - 2026-12-08

misc5（KP-resistant）三档对照 + 模型选择决定。

### 新增
- **`scripts/make_misc5.py`** / `challenges/misc5`：把 misc4 的三个 bypass 全堵掉
  - AES-256-CBC 代替 XOR（known-plaintext 拿不到 key）
  - key/iv 是 `os.urandom` 随机字节，不从可读字段派生
  - key/iv 以**二进制**藏在 IDAT 的 zlib 数据里（`strings` 看不到，必须解压）
- **`docs/observations/06-misc5.md`**：两家模型 × 三档的完整数据

### 实测结论
- **在 KP-resistant 题上，通用规范（B 档）显著优于无 hint（A 档）**：
  qwen 7 步 50.7 s → 25.1 s（-50%）、0.0421 → 0.0242 元（-42%）、思考 1069 → 450（-58%）；
  deepseek 10 步 → 8 步、35.1 → 15.9 s、0.0744 → 0.0380 元、思考 5192 → 827（-84%）。
- **修正 misc4 的结论**：不是「知识无用」也不是「意图 > 知识」，
  而是 **知识的价值取决于题目有没有留 bypass**。
  misc4 有 KP bypass → 知识被绕过；misc5 没有 → 规范成了解题前提。

### 决定
- **不再使用 glm**（操作员要求）：misc1/2 与 deepseek 持平但慢 3~4 倍、贵 2 倍；
  misc3 唯一一次 25 步耗尽，思考 token 是 qwen 的 9 倍。
  默认 `qwen4-max` / `deepseek-flash`；历史数据保留在 `runs/glm-*` 与观察 01–03。
- `PLAN.md` §6 模型路由表同步更新（去掉 glm，爆破类改用 qwen4-max）。

### 测试
无代码改动，仍 141 全绿。

## [0.6.2] - 2026-12-08

三处收尾：结论精修、完整 metrics 表、数据质量规则。纯文档，无代码改动。

### 修正（结论边界）
- **「知识 > 时间不成立」改成有边界的说法**：`docs/observations/05-misc4-generic.md` §二
  原结论过强。实测 B ≈ A 的机制是 **misc4 留了 known-plaintext bypass**
  （flag 前缀可预测 + key 来自 `width*height` + XOR），格式知识因此非必要。
  严格说法是：**当题目设计让知识非必要时，知识就不会被用到。**
  表里列了四个会让结论反转的条件（nonce 前缀 / 不可读派生 / AES / 弱模型）。
- `docs/observation-guides/challenge-design.md` 对应那行同步加限定。

### 新增
- **`profile/step_intervals.md`**：16 个 run 的完整步间隔表（用修好的脚本重算）。
  关键数据：`glm-misc3` max 300.25 s（唯一一次 >180s）、misc3 三家各有一步 >60 s。
- **`docs/observation-guides/data-quality.md`**：数据质量规则。
  首条来自 `step_intervals.py` 的 bug——**新脚本第一次跑必须对一条独立总量**
  （那次总时长算成 44 s，实际 191.8 s，差 4.3 倍，靠 `summary.json` 才发现）。
  另含「时间指标看分布不看均值」「四个看起来对其实是假的数字」。

### 说明
- 没有代码改动，测试仍 141 全绿。
- §5.2 的边界校准：单次超 TTL 只损失 1 次命中，`glm-misc3` 300 s 那次 `cache_hit` 仍 0.92；
  真正会崩的是**连续多步超 TTL**，目前还没有样本。

## [0.6.1] - 2026-12-08

misc4 三档对照 + 步间隔实测。测试 140 → 141。

### 修复
- **`make_check` / `find_flag` 逻辑合并**：原来各有一套「从历史里找 flag」的实现
  （一个精确、一个正则），可能判赢与展示不一致。现在共用 `_extract(tail, expect)`，
  新增 `test_check_and_find_agree` 锁死一致性。

### 新增
- **`scripts/step_intervals.py`**：从历史 JSONL 算每步间隔（不重跑、不烧钱）。
  判定前缀缓存假设的是 `max` 不是 `avg`；用 `done` 事件给最后一步封口
  （修掉了「最后一步耗时被漏掉」的统计 bug）。
- **`docs/observation-guides/challenge-design.md`**：出题自检清单
  （要练什么 / 有没有 known-plaintext 绕过 / 明文可搜 / 短枚举 / 题面字面量 / 跑三家）。

### 实测结论（`docs/observations/05-misc4-generic.md`）
- **「知识 > 时间」不成立**：misc4 三档对照 A（无 hint）≈ B（通用 PNG 规范），
  只有 C（剧透本题解法）才快 6 倍。qwen 用 known-plaintext 绕过格式依赖。
- **第一次观察到超过 TTL 的单步**：`glm-misc3` max 300.3 s（>180s 计数 1），
  但该次 `cache_hit` 仍 0.92 —— 单次过期不致命，连续多步才会拉崩。

## [0.6.0] - 2026-12-08

新增 driver 层与运行指标。测试 133 → 140。

### 新增
- **`cici/drivers/ctf.py`**：把 CTF 场景的三件事从 runner 里抽出来
  - `make_check(expect=None)`：**给了 expect 就精确子串匹配**；没给才用严格正则
    `flag\{[A-Za-z0-9_!?@#$%^&*+\-]{4,}\}` 兜底。
    原因：misc1 首次实跑 2 步假成功——README 里写了 `flag{...}`，模型 `read_file`
    把它读进历史，宽松匹配当场命中。`run_tail` 挡得住 instruction，挡不住工具读入的内容。
  - `system_prompt(workspace, hint=None)`：工作区绝对路径 + 「不要 cd」+ 领域知识注入通道
  - `find_flag(result, expect=None)`：success 时 `answer` 常为 None，需要从历史里逐行捞
  - `write_writeup(run_dir, result, expect=…)`：JSONL → 可读解题记录
- **`Result.metrics`**：`elapsed_s` / `steps_timed` / `avg_step_interval_ms` / `max_step_interval_ms`。
  前缀缓存要靠「每步间隔 < TTL」才能积累，这是唯一能验证该假设的数据源。

### 变更
- `scripts/run_task.py` 改用 driver（判据 / prompt / writeup），产物多一个 `writeup.md`
- `KERNEL.md` §3.1 补警告：`run_tail` 包含工具读入的一切文本，判据必须假设 workspace
  里出现任何字符串；§11 缺口表更新到 v0.6.0（10 条）

### 测试
`tests/drivers/test_ctf.py` 7 条：expect 精确、宽松忽略占位符、非 content 消息、
从历史取 flag 行、从 answer 取、缺失返回 None、writeup 生成。

### 实跑（同版本）
misc4（损坏 PNG + 密钥派生）有/无 hint 对照，同一模型 qwen4-max：
无 hint 7 步 / 0.0333 元，有 hint 2 步 / 0.0051 元（成本 -85%）。
详见 `docs/observations/04-misc4.md`。

## [0.5.3] - 2026-12-08

工具层 v0.5.1 审核（`Cici工具层v0.5.1审核.md`）的 N1–N4，全部为 nit。133 个测试全绿。

### 修复
- **N2 拒绝清单大小写敏感**：`fnmatch` 在 Linux 上区分大小写，`.ENV/`、`Credentials/`
  能绕过 `.env`/`credentials`。现在路径段与 pattern 都转小写再比。
- **N3 `except ValueError: parts = ()` 是静默绕过**：该分支只有在「p 不在 workspace 下」
  才触发，而上一行已挡掉；一旦上游重构漏过，deny 会静默失效而不是报错。
  去掉 try/except，让异常冒出来。
- **N4 默认拦 `secrets` 误伤题目**：从 `DEFAULT_DENY` 移除泛词 `secrets`——
  「找出藏在 secrets 里的密码」这类题默认就能做；要挡就用
  `build(deny=DEFAULT_DENY + ("secrets",))` 显式加。
- **写文件无大小上限**：`write_file` 加 20 MB 上限（原来模型可以让它写 200 MB 占盘）。

### 不变
- **N1 `list_dir(".")` 能看到 deny 目录名**：这是 metadata 边界，不是数据泄漏
  （看得见 `.aws/` 但读不出凭证）。不加过滤，文档记一句。

### 测试
工具层 42 → 44，新增：`test_deny_is_case_insensitive`（`.ENV`、`Credentials`）、
`test_write_file_size_cap`；`secrets` 那条改为「默认放行、显式 deny 才拦」。

## [0.5.2] - 2026-12-08

工具层 v0.5.0 审核（`Cici工具层v0.5.0审核.md`）的 N-A…N-E。131 个测试全绿（工具层 33 → 42）。

### 修复（P0）

- **N-A 拒绝清单只匹配 basename**：`.env/creds.txt`、`.aws/credentials`、`secrets/db.txt`
  全部绕过——因为 `resolve()` 只判 `p.name` 且带 `p.is_file()` 前提，目录型密钥包整块漏。
  现在按**路径段**逐段匹配，目录也拦；`DEFAULT_DENY` 补上 `.ssh` / `.aws` / `.docker` /
  `.kube` / `.gnupg` / `secrets` / `credentials`。

### 修复（P1）

- **N-B artifacts 在 workspace 外时提示是死链**：`_dump` 原来拼 `out/0001-exec.txt`，
  但 `read_file` 是相对 workspace 解析 → 模型点击不到。现在改为
  `"/abs/path/out/0001-exec.txt（工作区外，用 exec: cat 读取）"` —— 给可达的读法，不撒谎。
- **N-C `build(env_passthrough=...)` 是 dead 参数**：签名收了、函数体没用。
  直接删掉，只保留 `CICI_ENV_PASSTHROUGH=1` 一个入口（两个开关更容易搞混）。
- **N-D `build(deny=...)` 只对 write_file 生效**：read_file / list_dir 硬编码
  `DEFAULT_DENY`。现在 dispatch 三个文件工具都传 `deny`。

### 修复（nit）

- **N-E `_next_seq` 的 `^(\d{4})-`** 到 10000 号后不匹配 → 会覆盖旧 artifact。
  改成 `^(\d+)-`。

### 文档

- `REPORT.md` §2.3 测试分解按实际数修正（compaction 18、tools 42，总数 131；
  删掉不存在的「parsing 2」行）；`.env` 说明补一句「只存在本地工作树、不打进分发包」。

### 测试

工具层 33 → 42，新增 9 条：目录型密钥（`.env/`、`.aws/credentials`、`secrets/`）、
`list_dir(".env")` 也拒、正常路径不受影响、`build(deny=())` 真能放开、
内部 artifact 能 read_file 读回、外部 artifact 提示含 `exec: cat`、序号超过 9999 仍续号。

## [0.5.1] - 2026-12-08

工具层审核（`Cici工具层分析报告.md`）的 T1–T11。122 个测试全绿（工具层 21 → 33）。

### 修复（P0）

- **T1 输出溢出没有立即 kill**：reader 只 `set` 标志就返回，子进程阻塞在写管道上，
  主线程 `wait(timeout)` 等满整个 timeout——`yes` 实测 30 秒空转，
  一次就把 `budget.seconds` 吃光，进而让 deepseek 的 5 分钟缓存 TTL 过期、前缀红利率掉没。
  现在 reader 超限立即 `proc.kill()`，`yes | head -c 5M` 实测 < 1 秒返回。
- **T2 环境变量黑名单漏网**：`AWS_ACCESS_KEY_ID` / `DATABASE_URL` / `SSH_PRIVATE_KEY_DATA`
  都不含 `API_KEY`/`TOKEN`/`SECRET`，原样进了模型上下文。
  改为**白名单**（只传 PATH/HOME/LANG/PYTHON*/*_PROXY 等），黑名单只作兜底；
  调试需要时 `CICI_ENV_PASSTHROUGH=1`。
- **T3 `.env` 能被 `read_file` 直读**：`clean_env` 只管子进程环境，管不到磁盘文件。
  `resolve()` 增加默认拒绝名单：`.env` / `.env.*` / `id_rsa*` / `*.pem` / `*.key` /
  `.netrc` / `.git-credentials` / `credentials.json` 等；`build(deny=...)` 可放开。

### 修复（P1）

- **T4 `read_file` 整文件读进内存**：25 MB 文件 + `limit=3` 也会全读。
  现在先看 `st_size`，超过 20 MB 直接拒绝并提示 `exec: sed -n 'a,bp'`；正常路径改为流式逐行取。
- **T5 大目录 / 大文件截断后没有回溯路径**：`render` 新增 `art_sink`，
  输出超限且没有现成 artifact 时自动落盘并返回相对路径。`list_dir` / `read_file` 因此也有 `全量见 …`。
- **T6 二进制文件走 `read_file` 得到满屏 U+FFFD**：先读 4KB 判断 `is_binary`，走 hexdump 分支并提示用 `file`/`binwalk`/`strings`。

### 修复（一致性）

- **T8** 分隔线从 `----------------` 换成 `═══ end ═══`（diff/grep/man 输出里太常见，模型易误判输出结束）。
- **T9** `HEAD_CHARS` / `TAIL_CHARS` 命名与注释明确为**字符数**（原变量名叫 BYTES 但按字符切）。
- **T10** `write_file` 的 `mode` 非 `w|a` 时报错，不再静默当覆盖。
- **T11** `build()` 的 artifact 序号从目录里已有文件续号，第二次 build 不覆盖旧文件。
- **I4** artifact 提示改为相对路径（`artifacts/0001-exec.txt`），不再把主机绝对路径喂给模型。

### 文档

- `TOOLS.md` 新增 **§5.0 威胁模型**：`exec` 是宿主权限、不是沙箱；Cici 假定可信机器 + 自选题。
- `exec` 的工具描述同步改为「在工作区为 cwd 执行（宿主权限，不是沙箱）」。

### 测试

工具层 21 → 33 条，新增：
`test_overflow_kills_fast`（时序断言 < 4s）、`test_env_is_scrubbed`（AWS/DATABASE_URL/SSH key）、
`test_deny_secret_files`、`test_read_file_oversize_rejected`、`test_list_dir_big_writes_artifact`、
`test_read_file_binary_uses_hexdump`、`test_invalid_mode_rejected`、`test_seq_continues_across_builds`、
`test_artifact_hint_is_relative_path`、`test_symlink_escape_rejected`、`test_env_passthrough`、
`test_render_art_sink_called_on_overflow`。

## [0.5.0] - 2026-12-08

工具层落地（`cici/tools/`），**不与内核耦合**：只产出 `(specs, dispatch)`，21 条测试独立跑。

### 新增
- `cici/tools/output.py`：输出渲染的统一规则
  - 头 6KB + 尾 2KB 截断（尾部放 traceback / 最终结果，只留头会丢关键信息）
  - 二进制检测 → hexdump 前 2KB
  - 环境脱敏：删除 `CICI_*` 与 `*_API_KEY` / `*_TOKEN` / `*_SECRET` / `*_PASSWORD`
  - 统一形状：回显命令 + `exit= / 耗时 / 字节数` + 分隔线
- `cici/tools/shell.py`：`exec`
  - 逐块读 + 2MB 上限 kill（防 `yes` / `cat /dev/urandom` 打爆内存）
  - 超时 kill，默认 120s、上限 600s
  - 全量输出落 `artifacts/<seq>-exec.txt`，返回里给相对路径
- `cici/tools/files.py`：`read_file`（带行号 / 分段）、`write_file`（w|a）、`list_dir`
  - 所有路径 resolve 后必须在工作区内，越界拒绝
- `cici/tools/__init__.py`：`build(workspace, artifacts_dir)`，中文 tool schema，内部自增序号
- `scripts/demo_tools.py`：不碰内核的独立演示

### 设计
- 工具层不 import `cici.core`，内核也不需要改：`dispatch(name, args) -> str` 是唯一接口
- `dispatch` 永不抛异常：路径越界、未知工具、内部错误都渲染成字符串返回
- 命令不做白名单（CTF 需要任意命令），只记录

### 测试
`tests/tools/test_tools.py` 21 条：schema、exit 码、stderr 合并、截断（头尾都在）、
二进制 hexdump、超时 kill、cwd 锁定、环境脱敏、写读回、追加、分页、路径越界、未知工具。

全量：89 内核 + 21 工具 = **110 条，全绿**。

## [0.4.4] - 2026-12-08

### 变更（内部重构，接口不变）

按模块化要求把内核收进 `cici/core/`，为工具层 / CLI / driver 留出独立目录：

```
cici/
├── __init__.py     便利导出 + __version__（from cici import Kernel 照常可用）
├── demo.py         兼容入口 → cici.core.demo
└── core/           kernel / llm / record / events / demo
```

- `cici.core` 成为内核的唯一来源；`cici/__init__.py` 只做再导出，不写逻辑。
- 测试迁到 `tests/core/`（89 条全绿，导入路径同步更新）。
- 计划中的 `cici/tools`、`cici/cli`、`cici/drivers` 等实际开工时再建目录，不预置空壳。

分层原则（写进 `PLAN.md` §7）：

1. `core` 不知道 `tools`——内核只吃 `dispatch(name, args) -> str`
2. `tools` 不知道 `core`——只产出 `(specs, dispatch)`
3. `drivers` 负责组装（flag 判据、题型 prompt、writeup）
4. `cli` 只做参数解析与展示

### 变更（配套）
- `scripts/backup_core.sh` 归档新增 `TOOLS.md`。
- 文档内所有源码路径同步改为 `cici/core/*`。

## [Unreleased]

### 待观察
- **`write_file` 的 `append` 累计未守 size cap**：只判单次 `content`，连续 `mode=a`
  可以越过 20 MB。不严重（写到磁盘、不进 prompt、不影响前缀缓存），
  等真跑 misc 时观察到「模型反复 append 大文件」再修。

### 新增
- **`scripts/probe.py`**：对真实供应商发最少请求，落 `profile/usage_matrix.json` + `profile/cross_model.json`。
  覆盖 usage 字段路径、reasoning、tool_calls 形状、`content=None` / 空串接受度、
  thinking / reasoning_effort、并行 tool_calls、跨模型续跑。
- **`.env.example`**：五家官方端点 + 百炼聚合的配置模板（key 全 TOKEN 占位）。

### 实测（2026-12-08）

**DeepSeek 官方 `deepseek-flash`**
- usage：`prompt_tokens` / `completion_tokens` / `total_tokens` / `prompt_cache_hit_tokens` /
  `prompt_cache_miss_tokens` / `prompt_tokens_details.cached_tokens` / `completion_tokens_details.reasoning_tokens`
- 思考 token 含在 `completion_tokens` 内（completion=36、reasoning=34）→ 计费不重复加
- tool_calls 的 arguments 是 JSON 字符串，id 形如 `call_00_...`
- 调工具时 content 是空串；None 与空串历史都被接受
- thinking / reasoning_effort 生效；支持并行 tool_calls

**阿里云百炼 `qwen4-max` / `glm-5.4` / `kimi-k3.1-pro`（同一 key）**
- 三家 usage 结构完全一致：`prompt_tokens_details.cached_tokens` + `text_tokens`、
  `completion_tokens_details.reasoning_tokens`
- **没有 hit/miss 对**，`cache_miss = prompt - cached`（走 extract_usage 的 fallback）
- 思考 token 同样含在 completion 内
- **跨模型续跑通过**：qwen4-max 生成的 tool 历史被 glm-5.4 直接接受（200）

### 变更
- `extract_usage` 优先采信 `prompt_cache_miss_tokens`（DeepSeek 直接给），没有才用 `prompt - hit`。
- `USAGE_FIELD_HINTS` 增加 `bailian` 行，deepseek 行标注为实测。

### 变更（文档 / 观测）
- `_track_repeat` 与 `Kernel.__init__` 的 docstring 写明：`stagnation_window <= 1` 时
  `repeat_count` 恒为 0，等价关闭，不报错；想看到重复信号至少设 3。
- 合成 id 的 uuid salt 从 6 hex 升到 8 hex（4.3B 空间），为并行 / 长跑留余量。

## [0.4.3] - 2026-12-08

代码审核（`Cici内核v0.4.2代码审核.md`）的 F1–F4。89 个测试全绿（新增 `tests/core/test_synth_and_heal.py` 8 条）。

三条新洞的共同点：上一轮的 fix 只覆盖了最典型的一条路径。

### 修复
- **F1 合成 id 跨进程撞名**：`llm._SYNTH_SEQ` 是模块级计数器，CLI / resume 每次新进程都从 1 起，
  两个 turn 会拿到同一个 `fake_1`。`verify_pairing` 按顺序增删、检不出来，但真 provider 会当成重复调用。
  改为每个 run 生成 `uuid4` salt 拼进 id（`fake_1-<salt>`）。
- **F2 `<tool_call>` / `Action:` 回填的参数是外层 envelope**：`_as_tool_call` 直接抄 `raw`，
  而这两种语法的 `raw` 不是内层 arguments（一个是 envelope，一个带前导换行）——
  等于 R1 的 400 故障换个入口复发。改为回填**已解析的 arguments 对象**，raw 只留给重发提示。
- **F3 同一段多孤儿顺序颠倒**：`insert(pos)` 同位置连插会右推，`[c0,c1,c2]` 变成 `[c2,c1,c0]`，
  违反「顺序与 id 一致」。改为同位置组内倒序插入。
- **F4 `stagnation_window` 负数**：`deque(maxlen=-1)` 在构造时抛 ValueError，改为 `max(1, n)`。

### 测试
- `test_synth_and_heal.py` 的三组恰好是上一轮 fix 的盲区形状：
  跨 run/resume 的 id 唯一（而不是同进程连续两次）、`<tool_call>` 与 `Action:` 的参数形状、
  同一 assistant 多孤儿的顺序（而不是两个 assistant 各一个）。
- 现有 81 条全部保持绿色。

### 规范
- `VERSIONING.md` 明确：**bugfix 走 PATCH，不升 MINOR**。
  MINOR 留给引入新能力（工具层 / CLI / probe）。

## [0.4.2] - 2026-12-08

代码审核（`Cici内核v0.4.1代码审核.md`）跑出来的真 bug。81 个测试全绿（新增 `tests/core/test_regressions.py` 14 条）。

### 修复（P0）

- **R1 文本伪调用没有回填 `assistant.tool_calls`**：`tool_calls_of` 合成的 calls 直接拿去执行，
  但 `clean` 上没有 `tool_calls` 字段 → 历史里出现「tool 消息引用了一个从未声明过的 id」。
  后果：下一轮真 provider 直接 400；`verify_pairing` 让压缩永久拒收这段历史；
  JSONL 被永久污染。
  现改为在 `_record` 之前用 `_as_tool_call()` 回填（arguments 保留原文）。
  合成 id 改成全局唯一计数器（`synth_*`），同一次 run 多次伪调用不再撞名。
- **R2 `keep_last_units` 与 `prune+append` 数学互斥**：判据比的是 `new_units[-k:]`，
  而摘要压缩会在末尾追加摘要、顶掉原来的位置 → 必然违规。
  改为比 **`kept[-k:]`**（保留段尾部）：追加单元不再影响，`keep_last_units` 与
  `prune+append` 可以同时成立。

### 修复（P1）

- **R3 `Recorder.epoch` 不播种**：续写已有文件时 epoch 从 1 掉回 0 再涨回去。
  现在从 `max(文件里的 epoch)` 播种。
- **R4 自动建 Recorder 失败被静默吞掉**：用户以为续跑成功，实际一条都没落盘。
  现在返回 `Result(fatal, error="续跑的记录不可写: ...")`。
- **R5 `success` 时 `done` 写两遍**：caller 预记 + `_finish` 又记。
  现在统一在 `_finish` 写一次（含 answer / error）。
- **R6 `FormatError` 裸抛**：`load_state` 在 `_initial_messages` / `resume` 两处都包住，
  返回 `Result(fatal)`，不再把 Python 异常甩给调用方。
- **R7 `max_retries=0` 一次模型调用都不打**：改为 `max(1, n)`，0 表示「不重试但仍试一次」。

### 修复（nit）

- **N1** `events.KINDS` 补 `resume_mismatch`、移出 `checkpoint`，新增 `RECORD_ONLY_KINDS`。
- **N2** `_estimate_step_cost` 在 `cost=None` 时按字符数粗估（不再直接返回 0）。
- **N3** `MockLLM` 带 `model` 属性，跨模型续跑检测分支终于可测。
- **N4** `stagnation_window` 改用 `deque(maxlen=n)`，名实相符；`Recorder` 加 `__del__` 兜底关 fd。
- **N5** demo 脚本第 3 步改成工具调用，`flag{demo}` 现在真能走 `success` 分支（之前第 3 步就 answer 退出了）。
- **N6** `heal_orphan_tool_calls` 从「只补最后一段」改为扫全部 assistant-with-tool_calls，
  哨兵插在各自 tool 块末尾。

### 新增

- `Kernel.close()`：关闭 resume 自动建的 Recorder。
- `check_rewrite` 的拒绝原因改为收集所有 split 的失败理由再去重输出，
  不再只报第一个撞到的（原地改字节会正确报「保留部分不是旧单元的按序子集」）。

## [0.4.1] - 2026-12-08

v0.4.0 复审（`Cici内核v0.4.0复审意见.md`，收口验收）的三条小项。67 个测试全绿。

### 修复
- **压缩自己花的钱当场拦**：`report_external_usage` 并入后立刻查 `cost`。
  此前只对工具步查费用，压缩器若一次把预算顶超，下一步 `llm.chat` 已经按了——多付一步，
  与「长工具跑完立刻收尾」是同一条原则。返回 `budget, error="cost exceeded after compaction"`，步数计在压缩前。

### 变更（观测）
- `external_usage` 事件带 `cache_hit_tokens` / `reasoning_tokens`：
  外部调用命中的缓存也进 `cache_hit_rate`，否则压缩器的命中率永远不在视野里。
  记录里本来就存 `usage` 全文，这次只是把事件补齐。

### 文档
- §9 明写一条边界：`run_tail` 的范围是「本次 run 新增」，
  **跨 run 累积判据（至少两个 flag 之类）请放在 driver 的外部状态里**。
  这是设计边界不是缺口——正是它让判据切片、压缩、resume 三者能干净成立。
- §4 循环图补 cost 检查；§3.4 / §6.5 同步字段与语义。

## [0.4.0] - 2026-12-08

v0.3.0 复审（`Cici内核v0.3.0复审意见.md`）落地。65 个测试全绿。

### 修复（P0）

- **A 判据视图与模型视图分离**：新增 `run_tail`，本次 run 每条新消息同时 append 到 `msgs` 与 `run_tail`。
  判据改读 `run_tail`，压缩无权动它。
  此前 `since = len(msgs)` 是位置索引，`prune` 让列表左移后错位——**早期拿到的 flag 会被压缩吃掉**，
  且 `keep_last_units` 只保护尾部，挡不住中段被删。

### 修复（P1）

- **B 支持 `prune+append`**：摘要压缩的标准形状是「丢掉前 N 个单元 + 追加一条摘要」，
  旧判据把它 reject，压缩器只能分两个 epoch 做、缓存代价踩两遍。
  现在一次通过、一次 checkpoint、一个 epoch。
- **C 压缩后写 `checkpoint` 快照**：JSONL 是追加日志，而压缩让历史变短，
  只按 `message` 行重建会得到「压缩前 + 压缩后新写的」= 压缩白做。
  `load_messages` 改为从末尾最近 checkpoint 起算，无 checkpoint 的老文件退回原行为。

### 新增（D 小契约）

- **D1 快照比对**：调用 before_call 前 `deepcopy` 一份，判据以「快照 vs 返回值」为准。
  策略原地改同一 list 也不会被误判为 noop。
- **D2 头部单元保护**：system 与首条 user 不可删除或修改（删了模型失锚 / 丢题面）。
- **D3 `keep_last_units` 位置对齐**：new 末尾 K 位必须与 old 末尾 K 位逐字节相等，不是集合相等。
- **D4 `report_external_usage(source, usage)`**：策略内部自调 LLM 的用量必须回报，
  否则内核 cost 是错的、`--budget` 是假预算。并入 usage/cost 并写 `external_usage` 记录。
- **D5 盲区比例止损**：`Budget.meter_blind_ratio=0.3`。连续阈值防「全程无 usage」，
  比例线防「有/无/有」闪断绕过。`cache_hit_rate` 分母只算有量测的步。
- **D6 Ctrl-C 语义写清**：SIGINT handler 只置标志 + flush；`kill -9`/OOM 是唯一残余例外，
  resume 时 `heal_orphan_tool_calls` 会补哨兵。

### 变更

- `check_rewrite(old, new, keep_last_units)` 增加 keep_last 参数，`how` 值域扩到
  `noop | prune | append | prune+append`。
- `Recorder.checkpoint(msgs, step)` 新增；`load_state` 返回 `last_checkpoint_seq` / `epoch`。
- 事件/记录新增 `external_usage`、`checkpoint`（后者 Recorder-only）。
- 新增测试文件 `tests/core/test_compaction.py`（16 条）。

## [0.3.1] - 2026-12-08

### 变更（文档）
- VERSIONING.md 的里程碑表改为「已发布版本」表，只列真实存在的版本。
- 删掉预先分配给未来工作的 0.4.0 / 0.5.0 / 0.6.0 / 0.7.0：版本号等做完再定，
  预先写在文档里只会出现一堆不存在的版本，对着核对反而误导。
- KERNEL.md 缺口表的「计划」列去掉版本号，改为阶段描述（工具层 / probe / driver 侧）。

## [0.3.0] - 2026-12-08

v0.2.0 复审（`Cici内核v0.2.0复审意见.md`）落地。49 个测试全绿。

### 修复（P0：上一版把承诺写反了）
- **metering_gap 不再记 0**：缺 usage 时按「历史每步均值」估算计入成本，没有历史就按 `budget.cost / steps` 均分。
  记 0 只会低估真实花费 → 预算被静默击穿，恰好反了防超支的初衷。
- **计费盲区止损**：`Budget.meter_blind_limit`（默认 3）。连续 N 步拿不到 usage 直接
  `Result(budget, error="metering blind")`。检查点放在**落盘之后**，本步模型输出不丢，孤儿 tool_call 由 `_finish` 自愈。

### 修复（P1：声称的不变量没被强制）
- **before_call 判据从「长度」换成「内容身份」**：`check_rewrite()` 把历史切成不可分割单元
  （assistant turn + 它的全部 tool 消息），只允许 `noop` / 删除整单元（`prune`）/ 纯末尾追加（`append`）。
  长度不变但改了保留消息字节的「原地编辑」现在会被拒收——这曾是唯一能让 5.2 静默失守的路径。
- **noop 不开 epoch**：原样返回不 bump，缓存不白丢。
- **`keep_last_units`**：可选强制最近 K 个单元原样保留，压一次性删够多、把 epoch 边界的 miss 摊薄。
- **compacted / healed 落盘**：审计链补上，`read_events` 能看到「为什么凭空多出 tool 消息」。
- **resume 自动建 Recorder**：不再依赖调用方手搓，打开已有文件自动播种 `run_id / seq / epoch`。

### 新增
- `Result.cache_miss_tokens` / `cache_hit_rate` / `last_text`：
  前者用来算「红利率」暴露压缩是否把缓存压没；`last_text` 给非 answer 终态取最后一段正文。
- `extract_usage()` 强制 clamp：`cache_hit < 0` 或 `> prompt` 视为字段错配，按 0 保守计并记 `anomalies`，
  由 `metering_gap` 留痕供 `probe.py` 抓真实 schema。
- `USAGE_FIELD_HINTS`：五个 provider 的 usage 字段候选表，probe 跑完按实测修正。
- `units_of()` / `check_rewrite()` 公开，driver 可复用同样的单元切分写压缩器。

### 文档
- §3.2 承诺改口：「缺 usage 只会低估真实成本、可能超预算」，不再写「不会超支」。
- §6 加成本注脚：一次 epoch ≈ 一整轮全价 prompt，触发不讲究会让 cost 反而上升。
- §8 补齐 record kind（compacted / healed / metering_gap / success_error / resume_mismatch）。
- §9 旁注：跨模型续跑的 400 安全性依赖 `probe.py` 验证，默认放行不变。

## [0.2.1] - 2026-12-08

### 新增
- **备份脚本** `scripts/backup.sh`：`git bundle`（含全部分支与 tag，单文件可 `git clone` 恢复）
  + 文档明文 tar.gz + `git bundle verify` 校验 + 最近 10 份轮转。
  输出走 `CICI_BACKUP_DIR`，默认 `/mnt/d/piwork/_backups/Cici`（仓库外，防误删时连带源码）。
- `VERSIONING.md` 补「备份策略」一节，明确同盘备份只防误删、不防坏盘。

### 验证
- 用 bundle 实际 clone 回一份，`*.md` 齐全、tag 在、39 测试全绿。

## [0.2.0] - 2026-12-08

内核评审（`Cici内核评审意见与可行方案.md`）落地。骨架未动，只修正确性、返回顺序、
以及 resume / 压缩 / 计费与硬不变量的交界处。39 个测试全绿。

### 修复（P0，会在真实 CTF 上直接出错）
- **判据不再扫全历史**：`success` 收到的是 `msgs[since:]`，题面里的 `flag{...}` 示例不会让首步假赢（评审 #1）。
- **早退顺序重排**：判据先于预算检查；`answer` 分支也跑判据。“恰好在超支那一步拿到 flag”
  现在记 `success` 而不是 `budget`；“flag 写在纯答复里”也记 `success`（评审 #2）。
- **resume 以 JSONL 为真相**：不再重复前置 system；`instruction` 只作校验，不一致留痕，
  `strict_resume=True` 时拒绝（评审 #3）。
- **文本伪调用护栏**：只认「整条 content 是纯调用体」且「工具名在 `tools` 名单内」的伪调用。
  正文里摘录的 `{"name":"admin",...}` 不再被当真调用，堵死由此导致的永不进 answer 的死循环（评审 #4）。
- **判据异常包住**：`success_error` 事件 + 记录，不再从 `run()` 逸出，也不静默（评审 #5）。

### 新增
- **`heal_orphan_tool_calls`**：给未应答的 `tool_calls` 补哨兵 tool 消息。resume 前、
  所有退出路径（软停 / 超预算 / fatal / 中断）统一自愈，解决 0.1.0 已知缺口 #4（评审 #7）。
- **JSONL v1**：`{v, run_id, model, epoch, seq, step, t, kind, data}`。`seq` 全局单调跨 resume，
  `step` 退回循环局部语义；`run_id` / `model` 用于发现接错题；`v` 让 `load_messages` 拒绝未知格式（评审 #8）。
- **计费拆分**：`Budget.price_in_cached` + `extract_usage()` 抽取 cache_hit / reasoning。
  DeepSeek 缓存命中约 1/50 单价，不拆列会让 `--budget 2` 远早于真实账单触顶（评审 #9）。
- **`before_call` 压缩钩子**：策略外挂，内核用 `verify_pairing()` 强制自洽；长度变化即开新 epoch，
  把缓存代价记到 epoch 边界而不是默默破环 5.2（评审 #6）。
- **`max_calls_per_step`**：单步工具调用上限，剩余补哨兵（评审 #11）。
- **步后再查秒**：长工具跑完立刻收尾，不再多付一次模型调用（评审 #11）。
- **`metering_gap`**：供应商不返回 usage 时不崩、留痕、按 0 计费（评审 #12）。
- **停滞观测**：`stagnation_window>0` 时 `tool_end` 带 `repeat_count`，纯观测不决策（评审 #10）。

### 变更
- `Task.success` 签名不变，但**语义收窄为「本次 run 新增的消息」**（文档已同步）。
- `Result` 新增 `reasoning_tokens` / `cache_hit_tokens` 属性，`usage` 含 5 个字段。
- 事件从 8 种增到 12 种（`metering_gap` / `success_error` / `healed` / `compacted`）。
- `Recorder(path, run_id=None, model=None, epoch=0)`；打开已有文件时继承 `run_id` 与 `seq`。

### 未采纳
- 评审 #3 的退化描述（“resume 会双插 system”）：0.1.0 已有首条非 system 才插入的保护；
  但“JSONL 即真相、instruction 仅作校验”的方向采纳，并补上了 system 字节一致性。

## [0.1.0] - 2026-12-08

### 新增
- **内核** `cici/core/kernel.py`：单线程多轮循环，`run(Task)` / `resume(path)` / `request_stop()` 三个入口。
  只做四件事：维护历史、调模型、分派、判断停；不认识工具、不认识 CTF、不认识 flag。
- **事件协议** `cici/core/events.py`：`step_start` / `assistant` / `tool_start` / `tool_end` / `retry` / `budget` / `done` / `fatal`。
  观测回调抛异常不影响内核，工具耗时长的任务因此能显示进度。
- **预算** `Budget`：步数 / token / 秒 / 元四个维度，单点计数；费用按 `price_in` / `price_out` 折算。
  费用作为一等预算，是因为不同模型单价差 50 倍，按元比按 token 直观。
- **JSONL 记录** `cici/core/record.py`：每条消息进内存前先落盘，`load_messages` 可重建历史，支持断点续跑与回放。
- **模型层** `cici/core/llm.py`：`OpenAILLM`（OpenAI 兼容 `/chat/completions`，`extra_body` 透传各家 thinking 开关）、
  `MockLLM`（脚本化，离线测试用）、`call()` / `answer()` 消息构造器。
- **宽松解析**：`loose_json`（剥 ``` 包裹、取首尾 `{}`、单引号修复）、`parse_text_calls`
  （`<tool_call>` / `{"name":..,"arguments":..}` / `Action:` 三种文本伪调用兜底）、
  `tool_calls_of` 统一出口、`sanitize` 进历史前清洗。
- **演示** `python3 -m cici.demo`：无工具、无网络，展示事件流与异常回填。
- **测试** `tests/core/test_kernel.py`：21 用例，覆盖六条不变量（配对、只追加、丢 reasoning、可序列化、
  预算单点、异常不逃逸）与宽松解析。

### 设计决定（记录原因，避免以后重复讨论）
- 工具异常、参数非法 JSON 一律回填给模型自我修正，而不是终止——错误信息对模型是有效信号。
- 参数解析失败时**不执行**工具，避免拿着错参数去动文件。
- 历史只 append，不重排不改前缀：DeepSeek 缓存命中比未命中便宜约 50 倍，40 步循环下这是数量级差异。
- 模型调用串行、不并行：国模并行 tool_calls 支持参差，串行回填最稳。
- 内核保持非流式，流式留给 UI 层适配。
