# Cici 工具层 v1.0.0 审核：要不要模块化，怎么拆才不亏

> 对象：`D:\1\Cici-core-v1.0.0\cici\tools`（4 个文件、668 行、4 个工具）
> 结论：**要，但只能拆三刀**——把"数据 / 环境 / 落盘"从入口和渲染里分出去。
> 交付 `Cici-core-v1.0.1`，接口不变、200 用例全绿、五项热路径基准全部持平。

---

## 1. 先说结论

工具层**不像内核那样需要大拆**。它只有 4 个工具、4 个文件，依赖已经是单向的
（`__init__ → files/shell → output`）。真正混装的只有三处：

| 位置 | 混了什么 |
|---|---|
| `__init__.py` 180 行 | 4 条 schema（纯数据）+ `build`/`dispatch` 装配 + artifact 序号与落盘闭包 |
| `output.py` 166 行 | 输出渲染（截断/hexdump）+ **子进程环境白名单**（`clean_env`，只服务 exec） |
| `build()` 内部 | `_dump` 闭包同时管「序号续号」「工作区外提示」「写盘」 |

拆这三处有实际收益（每个文件一句话能说清），且**不碰热路径**。

---

## 2. 拆完的样子

| 文件 | 行数 | 一句话 |
|---|---|---|
| `__init__.py` | 87 | 装配：`build()` 返回 `(specs, dispatch)` |
| `specs.py` | 76 | 四个工具的 OpenAI schema（纯数据） |
| `files.py` | 180 | `read_file` / `write_file` / `list_dir`（含路径边界与 deny） |
| `shell.py` | 143 | `exec`：进程组、超时、溢出即杀 |
| `env.py` | 49 | 子进程环境白名单（从 `output.py` 搬出） |
| `output.py` | 132 | 输出截断 / hexdump / 落盘提示 |
| `artifacts.py` | 53 | 超限输出落盘（`ArtifactSink`，从闭包提成类） |

依赖仍然单向：`__init__ → {files, shell, specs, artifacts} → {output, env}`，无环。
`output.clean_env` 保留 re-export，测试与老代码里的
`from cici.tools.output import clean_env` 不用改。

---

## 3. 性能账（拆前 vs 拆后，同机 3 轮取最小）

| 热路径 | 1.0.0 | 1.0.1 | 变化 |
|---|---|---|---|
| `dispatch read_file` ×500 | 32.50 ms | 31.07 ms | -4.4% |
| `dispatch list_dir` ×500（50 个文件） | 219.10 ms | 218.75 ms | -0.2% |
| `dispatch exec(true)` ×100 | 157.51 ms | 156.75 ms | -0.5% |
| `render 20KB` ×2000 | 20.29 ms | 20.50 ms | +1.0% |
| `clean_env` ×5000 | 19.41 ms | 19.18 ms | -1.2% |

全在噪声内。`ArtifactSink` 只在**输出超限落盘**时被调用（正常工具调用走不到），
`env.py` 只是把函数换个文件定义，调用点仍是每个 exec 一次。

基准脚本 `scripts/bench_tools.py`，可复跑：

```bash
cd D:/1/Cici-core-v1.0.1 && python3 scripts/bench_tools.py 3
```

---

## 4. 刻意不做的三件事

- **不把 `dispatch` 的 if 链换成注册表**。dict 查找不比 `name == "exec"` 快（都是几次比较），
  但会把「未知工具」从一行显式 `return` 变成隐式 fallback；而且注册表要额外维护
  `name → (fn, 参数转换)` 的映射，四个工具不值。
- **不拆 `files.py` 的 `resolve()`**。三个文件工具共用同一套边界（越界 / deny 名单 /
  大小写归一），拆出去只是多一处 import，边界更难一眼看全——它是这个文件里**最该集中**的东西。
- **不给 `output.py` 再分层**。`is_binary` / `hexdump` / `render` 是纯函数集合，没有状态可拆；
  再切只会得到三个十几行的文件。

---

## 5. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **200 全绿**（`tests/` 一行未改） |
| 工具层 fuzz | 40 轮 × 20 操作 → 0 |
| 集成 fuzz（真工具 × 真内核） | 40 轮 → 0 |
| 内核常规 fuzz | 60 → 0 |
| 重复定义检查 | 7 个文件全部 ok |
| 基准 | 五项持平（见 §3） |

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.0.1\` | 工具层拆分版（`__version__ = 1.0.1`），200 用例全绿 |
| `D:\1\Cici-core-v1.0.1\scripts\bench_tools.py` | 工具层热路径基准 |
| `D:\1\Cici-core-v1.0.1.patch` | `1.0.0 → 1.0.1`（579 行） |
| `D:\1\Cici-core-v1.0.0\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.0.1
python3 -m unittest discover -s tests     # 200 OK
python3 scripts/bench_tools.py 3
python3 scripts/fuzz_tools.py 40
```
