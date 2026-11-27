# 阻断 agy 自动升级：更新源锁

> 解决的问题：补丁打好了，但 agy 静默升级把整个可执行文件换掉，补丁随之消失，
> 侧边栏重新报 `this account is not eligible ... not available in your location`。

---

## 一、为什么"只读 + 环境变量"挡不住

2026-11 期间，同一个问题按以下版本节奏复发了 5 次：

| 日期 | agy 版本 | 结果 |
|---|---|---|
| 11/17 | 1.5.9 | 首次定位补丁点 |
| 11/19 | 1.5.10 → 1.5.12 | 开机后自动升级，补丁丢失 |
| 11/25 | 1.5.16 | kill agy 触发升级检查，补丁丢失 |
| 11/27 | 1.5.18 | 11/26 14:53 静默升级，补丁丢失 |

期间试过并**失败**的手段：

| 手段 | 为什么无效 |
|---|---|
| `attrib +R agy.exe` | 升级不是"写文件"，是 `MoveFileEx` 整文件替换，只读属性对新文件不生效 |
| `AGY_CLI_DISABLE_AUTO_UPDATE=1` | 只覆盖 CLI 直连路径；IDE 通过 hub 拉起的 agy 走另一条分支，不读该开关 |
| `heal_watch.py` 轮询 | 时间窗覆盖不到：升级发生在 agy 启动瞬间，轮询发现时已晚，只能事后重打 |
| `icacls /deny` 锁文件 | 拒绝 ACE 连带 `SYNCHRONIZE`，文件连读都失败，且不可逆（详见 AGENT.md 禁止事项） |

共同点：**都是"事后补救"或"堵执行"，没有堵住"下载"这一步**。

---

## 二、更新是怎么发生的

agy 的版本元信息在：

```
%USERPROFILE%\.gemini\bin\agy.version.json
```

原厂内容（节选）：

```json
{
  "version": "1.5.18",
  "size": 245461240,
  "sha512": "53605db7...",
  "releaseBaseUrl": "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app",
  "lastCheckAt": 1795743007160
}
```

启动时 agy 读取 `releaseBaseUrl`，向它查询最新版本；若有新版，下载完整二进制后
**整文件替换** `agy.exe`，并重写这份 json 的 `version` / `size` / `sha512` / `mtimeMs`。

关键点：替换目标是一个**新文件**，所以原文件的只读属性、ACL、甚至正在运行的进程句柄
都拦不住它（Windows 允许 rename 正在运行的可执行文件）。

---

## 三、方案：把更新源指向不可达地址

既然拦不住"替换"，就让它**拿不到包**。

```bash
python tools/lock_agy_update.py --apply
```

做的事：

1. 备份原文件到 `agy.version.json.orig`（仅首次）
2. 把 `releaseBaseUrl` 改为 `http://127.0.0.1:1/agy-update-disabled`
3. 写回后设为只读，防止 agy 把它改回去

修改后：

```json
{
  "version": "1.5.18",
  "releaseBaseUrl": "http://127.0.0.1:1/agy-update-disabled"
}
```

`127.0.0.1:1` 是保留端口，本地必然无人监听，连接立即被拒绝（不是超时，不会拖慢启动）。

### 为什么这一层有效

- 更新检查失败 → 走本地已有版本分支 → **不下载、不替换**
- 不影响 agy 启动、登录、模型拉取（更新检查与业务链路彼此独立）
- 不需要管理员权限（hosts 方案需要，实测 hosts 不可写）

### 为什么不改 hosts

理论上屏蔽 `antigravity-cli-auto-updater-974169037036.us-central1.run.app` 也行，但：

- 改 `C:\Windows\System32\drivers\etc\hosts` 需要管理员，普通会话写入被拒
- 该域名是 Cloud Run 托管，IP 会漂移，未来换域名就失效
- 影响面更大（同一台机器上其它组件若也用该域会被一起挡掉）

`version.json` 是 agy **自己读的配置**，作用域最小、可控性最好。

---

## 四、验证

```bash
python tools/lock_agy_update.py --check
```

期望输出：

```
version.json : C:\Users\<user>\.gemini\bin\agy.version.json
agy version  : 1.5.18
releaseBaseUrl: http://127.0.0.1:1/agy-update-disabled
已锁定更新    : YES
文件只读      : YES
VERDICT      : LOCKED
```

更进一步的验证：重启 agy 后再查一次。若 `releaseBaseUrl` 仍是死地址、只读仍为 YES，
说明 agy 没有在启动时把它重置（实测 1.5.18 保持稳定）。

```bash
python tools/fix_agy.py --restart
python tools/lock_agy_update.py --check
python tools/heal_agy.py --status
```

`heal_agy.py --status` 现在会多输出一行 `更新锁 : 已锁`。

---

## 五、回滚

需要恢复官方更新能力时：

```bash
python tools/lock_agy_update.py --restore
```

从 `agy.version.json.orig` 还原并保持只读。之后 agy 会重新开始检查更新——
注意这也会让补丁在下一次升级时再次丢失。

---

## 六、与本仓库其它防线的分工

| 防线 | 拦住什么 | 生效时机 |
|---|---|---|
| **更新源锁（本方案）** | 升级包下载 | 升级发生前，**唯一治本** |
| 只读属性 | 本进程直接写入 | 升级发生中，可被绕过 |
| `AGY_CLI_DISABLE_AUTO_UPDATE` | CLI 路径的更新检查 | 升级发生前，覆盖不全 |
| `heal_agy.py` | 已发生的覆盖 | 升级发生后，兜底 |

四者不冲突，推荐全上。但只有第一道能真正阻止"版本被换掉"。

---

## 七、已知限制

- 若用户**手动重装 / 全新安装** Antigravity，`agy.version.json` 会被重新生成，
  锁随之失效，需要重跑 `lock_agy_update.py --apply`
- 锁只影响更新，不影响任何在线功能；模型、登录、配额都走各自的域名
- 长期停留在旧版本可能与新版服务端协议不兼容（目前 1.5.18 未见问题）；
  若某天出现接口不兼容，`--restore` 后升级到新版本，再重新定位补丁点
  （见 [reverse-engineering.md](reverse-engineering.md)）
