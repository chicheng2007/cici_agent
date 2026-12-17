# 版本约定

和 Cici / Normal Cici 同一套规矩，只是把 Python 的检查脚本换成了 Node。

## 1. 改动的第一步是定版本号

| 类型 | 什么时候 | 例子 |
|  | **引擎优先**：修 cfg.python 旧默认值导致跳过引擎 |
|  | pickKey 兜底：只填一个 key 就用它（填错栏也能跑） |
|  | fatal/stderr 不再沉默 + 没配 key 时直接提示 |
|  | 修换机即坏：默认根改用应用数据目录（），校验放宽 |
|  | 打包成 NSIS 安装包（引擎 PyInstaller 打进包）+ 技能面板 + 分组工作区 + 交付文件 |
|---|---|---|
| **MAJOR** | 破坏兼容（改 IPC 契约、改数据格式） | 0.x → 1.0 |
| **MINOR** | 加能力（新页面、新引擎、流式 tail） | 0.1 → 0.2 |
| **PATCH** | 修 bug、改文档、加测试、调样式 | 0.1.0 → 0.1.1 |

**不预分配版本号**：下一版叫什么，等做完、看它到底动了什么再定。

## 2. 每次改动走六步

```bash
# 1) 改代码
# 2) 三处版本号同步：package.json / src-tauri/Cargo.toml / src-tauri/tauri.conf.json
# 3) CHANGELOG.md 顶部加条目（含「为什么」）
# 4) 提交 + 打 tag
git add -A && git commit -m "feat(scope): 一句话说清做了什么"
git tag v0.x.y

# 5) 验证六处一致
npm run check:version
```

## 3. 提交信息

```
type(scope): subject

type:  feat / fix / docs / test / chore / refactor
scope: shell / rust / engines / views / styles / docs
```

subject 说「做了什么」，正文说「为什么」。

---

## 已发布版本

| 版本 | 主要内容 |
|---|---|
| `0.1.0` | 骨架：Tauri v2 窗口 + 双引擎抽象（cc/ncc）+ 列表页 + 轨迹页（只读） |
| `0.1.1` | 打通 Windows 构建（MSVC）+ 应用图标 + 界面图标化（exe 6.1MB / msi 2.3MB） |
| `0.2.0` | 三栏布局 + 交互式对话 + 会话管理 + 思考折叠；测试 11 → 55 |
| `0.2.1` | 补静态测试（空数据 / 坏 JSON / 排序）；45 → **67** |
| `0.3.0` | 设置模块化 + API key 前移 + 分组配色 + 抽屉；测试 67 → **89** |
| `0.4.0` | **打包成 NSIS 安装包**（引擎 PyInstaller 打进包）+ 技能面板 + 分组工作区 + 交付文件 |
| `0.4.1` | 修换机即坏：默认根改用应用数据目录（`home.rs`）+ 校验放宽 |
| `0.4.2` | fatal / stderr 不再沉默 + 没配 key 时直接提示 |
| `0.4.3` | `pickKey` 兜底：只填一个 key 就用它（填错栏也能跑） |
| `0.4.4` | **引擎优先**：修 `cfg.python` 旧默认值导致跳过引擎（跑成 `python -m cici`） |
| `0.4.5` | 前端分层重构（core / app / views/sidebar）+ 样式按区块拆分 + 清理 13G 构建产物 |
| `0.5.0` | **引擎换 Rust 版**：单一 `cici-engine.exe`（自带 bridge）+ 内核 cici-core-rust 1.0.0 |
| `0.5.1` | 前端清理：图标 448→24、删旧列表视图/死导出/死样式，JS -32% |
| `0.5.2` | 修分组创建/折叠/返回空白、技能编辑、目录选择、运行总结、工具详情宽度 |
| `0.5.3` | 助手输出 Markdown 渲染 + 用户气泡贴右 + 技能空态两行 |

**未来工作不预分配版本号。**
