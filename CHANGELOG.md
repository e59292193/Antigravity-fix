# 变更记录

本仓库记录的是**修复工具本身**的演进。Antigravity / agy 的版本兼容性见文末矩阵。

---

## v1.2.0 — 2026-11-27

从"事后重打"转向"源头阻断"：不再跟 agy 的升级赛跑。

**背景**

agy 在 11/26 14:53 静默升级到 **1.5.18**，把 `agy.exe` 整文件替换，补丁与只读属性一起消失。
用户侧表现为：浏览器显示"您已成功完成身份认证"，回到 IDE 仍报
`this account is not eligible ... not available in your location`。
排查时三项同时成立——`fix_agy.py --check` 显示**原厂**、`patch_ide.py --check` 显示
主窗口补丁在位、`refresh_models.py` 显示账号为 Pro 且 41 个模型正常——
说明账号与主进程都没问题，唯一缺口是 agy 二进制被换掉。

这是 1.5.9→10→12→16→18 的第 5 次复发，说明"只读 + 环境变量 + 轮询自愈"整套防线
只是兜底，无法阻止升级本身。

**新增**

- `tools/lock_agy_update.py` —— 更新源锁
  - 把 `%USERPROFILE%\.gemini\bin\agy.version.json` 的 `releaseBaseUrl`
    从官方更新服务器改为 `http://127.0.0.1:1/agy-update-disabled`
  - 备份原文件为 `agy.version.json.orig`，`--restore` 可还原
  - 写回后设只读，防止 agy 启动时把它改回去
  - `--check` 输出 `VERDICT: LOCKED / NOT-LOCKED`
  - 不需管理员权限（hosts 方案需要，且 Cloud Run 域名会漂移）
- `tools/patch_ide.py` —— `main.js` 登录补丁 A/B（2.5.x～2.7.x 双令牌场景）
- `tools/refresh_models.py` —— 重启 agy 刷新模型目录，打印账号 / 模型数量 / 结论
- `tools/model_guard.py` —— 模型目录守护（后台常驻，可选）
- `docs/auto-update-lock.md` —— 更新机制、方案取舍、验证与回滚的完整说明

**修改**

- `tools/heal_agy.py`
  - 新增 `ensure_update_lock()`：在补丁缓存判重**之前**先检查并重建更新锁
  - `--status` 增加 `更新锁 : 已锁/未锁` 一行
  - 效果：即使补丁缓存命中（文件没变），更新锁缺失也会被立刻补上
- `README.md`
  - 快速修复从三步变四步，明确"锁更新源不能省"
  - 更正原"核心保证"里"只读 + `AGY_CLI_DISABLE_AUTO_UPDATE=1` 可阻断自动升级"的说法
    ——实测两者都挡不住整文件替换
- `AGENT.md` —— 防复发章节新增"防线 0：更新源锁"，并说明其余三道的真实边界

**兼容性**

- agy 1.5.16：`ValidateAndOnboardAccount` 入口 RVA `0x251a180`，补丁字节不变
- agy 1.5.18：入口 RVA `0x25bf160`（file `0x25be760`），合格块 RVA `0x25bf5ba`，
  仍是 `55 48 89 e5 e9 51 04 00 00`（rel=0x451）
  - 验证：重启后 `cli.log` 出现 `has_auth_token has_token=true`、
    `get_auth_status valid=true`，41 模型（neon×5 / hydrogen×7）

**未改动**

- `tools/agydis.py` 保留仓库内更完整的反汇编版本（工作目录那份是精简副本）
- `tools/fix_agy.py` 1.5.18 下结构未变，无需修改

---

## v1.1.0 — 2026-11-19

针对"重启后又被升级覆盖"的复发场景补齐兜底。

**新增**

- `tools/heal_agy.py` —— 自愈
  - `(size, mtime)` 缓存判重，文件没变时几乎零开销
  - 缺补丁则调用 `fix_agy.py` 重打，并恢复只读属性
  - 只有"本次刚打过补丁"才结束 agy 进程，让 IDE 用新二进制重生
- `tools/heal_watch.py` —— 盯梢
  - 拉起 IDE 后按间隔轮询多轮，覆盖"升级包还没下完"的时间窗
  - 配合启动器 / 登录自启使用，无需管理员权限
- `AGENT.md` 新增"防线 4：自愈守护"，并写明**禁止用 ACL 锁 agy.exe** 的原因

**修复**

- `tools/fix_agy.py`、`tools/verify_hub.py`：`tasklist` 输出改为显式 `decode("gbk","replace")`
  - 原写法 `text=True` 在 GBK 控制台会抛 `UnicodeDecodeError`，reader 线程崩溃后 stdout 变 `None`
  - 表现：`--restart` 阶段报 `AttributeError: 'NoneType' object has no attribute 'splitlines'`

**兼容性**

- agy 1.5.12：`ValidateAndOnboardAccount` 入口 RVA `0x21c4720`，合格块 `0x21c4b7a`，
  补丁字节仍是 `55 48 89 e5 e9 51 04 00 00`（rel=0x451），无需改代码

---

## v1.0.0 — 2026-11-17

首个公开版本，把 2026-09 至 2026-11 的完整排查成果沉淀为可复用工具包。

**新增**

- `tools/fix_agy.py` —— 核心补丁工具
  - 解析 Go `pclntab` 定位 `authclient.ValidateAndOnboardAccount`，**不写死文件偏移**
  - 自动判别 pcHeader 两种布局（有无 textStart），兼容不同 Go 版本
  - 在函数体内定位"合格块"（`lea rax,[type]` + `call newobject` + `mov byte[rax+8],1`）
  - 入口改写为 `push rbp; mov rbp,rsp; jmp <合格块>`
  - 自动备份、同步 `version.json` 的 size/sha512、设只读
  - 文件被运行中进程占用时自动降级为"改名换文件"，无需关闭 IDE
  - `--check` / `--dry-run` / `--restore` / `--restart`
- `tools/diagnose.py` —— 只读诊断，输出 8 种结论码，支持 `--json`
- `tools/verify_hub.py` —— 通过本地 hub RPC 验证 `hasValidAuth` 与模型目录
- `tools/launch_ide.py` —— 自动发现 IDE 路径与代理端口，注入代理变量后启动
- `tools/agydis.py` —— 反汇编辅助（按函数名/机器码/调用点检索）
- `scripts/launch-ide.cmd` —— 双击即用的启动器
- `docs/` —— 根因、日志对照、逆向方法、历史 main.js 补丁、原始归档

**关键结论（相较于早期判断的修正）**

- 早期认为补丁应打在 `(*ServerBackend).handleAuthResult.func1`，
  实测证明那段是**死代码**（寄存器已被 `xor` 清零，条件恒成立），从未生效
- 真正的闸门是 `authclient.ValidateAndOnboardAccount`，且有 4 个真实调用者，
  因此必须做**入口接管**而非分支修补
- "修好又坏"的唯一原因是 agy 静默自动升级覆盖了二进制，不是补丁失效

---

## 版本兼容矩阵

| 本工具 | agy | Antigravity IDE | 状态 |
|---|---|---|---|
| v1.0.0 | 1.5.9 | 2.7.0 (build 1.107.0) | ✅ 已验证（函数 file 0x2b890e0 / 合格块 RVA 0x2b89f3a） |
| v1.0.0 | 1.5.10 | 2.7.0 (build 1.107.0) | ✅ 已验证（函数 file 0x2299280 / 合格块 RVA 0x229a0da） |
| v1.1.0 | 1.5.12 | 2.7.x | ✅ 已验证（入口 RVA 0x21c4720 / 合格块 0x21c4b7a） |
| v1.2.0 | 1.5.16 | 2.7.x | ✅ 已验证（入口 RVA 0x251a180） |
| v1.2.0 | **1.5.18** | 2.7.x | ✅ 已验证（入口 RVA 0x25bf160 / file 0x25be760 / 合格块 0x25bf5ba） |
| v1.0.0+ | 1.5.x 其它 | 2.7.x | ⚠️ 未验证，理论上可自适应；失败请按 `docs/reverse-engineering.md` 定位 |
| v1.0.0+ | < 1.5.9 | 2.7.x | ❌ 结构不同，需重新定位 |
| v1.0.0+ | 任意 | ≤ 2.5.5 | ❌ 该版本无 agy 闸门，请改用 `docs/legacy-mainjs.md` |

**agy 升级后要做什么**

1. 先跑 `python tools/diagnose.py`
2. 若 `VERDICT: PATCH_MISSING` → `python tools/fix_agy.py --restart`
3. 接着跑 `python tools/lock_agy_update.py --check`；若 `NOT-LOCKED` →
   `--apply`（升级会重写 `version.json`，锁可能一起丢）
4. 若报"未找到函数/合格块" → 按 `docs/reverse-engineering.md` 手动定位，
   并把新地址提 issue 或在本地改 `fix_agy.py` 的特征（一般不需要）

> 顺序很重要：**先 lock，再 restart**。否则 restart 触发的更新检查会在你锁之前先跑一次。

---

## 已知限制

- 仅支持 Windows x64（补丁依赖 PE 节映射 `RVA - 0xA00`）
- 仅支持 agy 的 Go 二进制布局（magic `F1 FF FF FF`）
- 入口接管会让 `SetProjectID("")` / `SetUserTier("")` 为空，
  首次拉取的模型目录可能残缺；重启 agy + Reload Window 即补全
- 不解决账号层面的地区限制（本工具只是绕过客户端误判，不改变服务端授权）
