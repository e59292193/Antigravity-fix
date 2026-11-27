#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""模型目录守护 —— 登录后模型列表缺 neon / hydrogen 时自动重拉。

问题（2026-11-23 定位）
----------------------
换账号或重新授权后，hub 会在登录成功的一两秒内就去 fetchAvailableModels，
此时服务端侧的 project / tier 还没就绪，只返回基础集（26 个，无 neon/hydrogen），
而且这个结果会在 agy 进程生命周期内被缓存。重启 agy 后会重新拉取，恢复到 39 个。

重要：2026-11-23 10:35 撤掉了"自动重启 agy"。
------------------------------------------------
自动重启会反复重置登录上下文，用户观察到"模型一修好，额度就切回另一个账号"，
而且早期版本每 20 秒调用 netstat/tasklist/taskkill 没隐藏控制台，一直弹黑窗。
所以本脚本**默认只监控、只报告，绝不动手**；只有显式加 --auto 才会重启 agy。
需要一次性修复请用：`python tools/refresh_models.py --fix`（同样已隐藏窗口）。

用法
----
    python  tools/model_guard.py --check       # 单次检查后退出
    pythonw tools/model_guard.py               # 只读监控（默认，不重启 agy）
    pythonw tools/model_guard.py --auto        # 允许自动重启 agy（不推荐）

日志
    tools/model_guard.log
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import refresh_models as rm  # noqa: E402

LOG = os.path.join(HERE, "model_guard.log")
LOCK = os.path.join(HERE, "model_guard.pid")
COOLDOWN = 240          # 两次重启 agy 的最小间隔（秒）
MAX_HEALS = 3           # 连续修复次数上限，超过就长时间退避
BACKOFF = 1800          # 退避时长（秒）
PAID_PLANS = ("Pro", "Ultra", "Teams", "Enterprise", "Enterprise Self-Hosted")


def already_running():
    """单实例：pid 文件里的进程还活着就直接退出，避免重复启动多个守护。"""
    try:
        with open(LOCK, "r", encoding="ascii") as f:
            pid = int(f.read().strip() or 0)
    except Exception:
        return False
    if not pid or pid == os.getpid():
        return False
    return rm.pid_alive(pid)


def write_lock():
    try:
        with open(LOCK, "w", encoding="ascii") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass


def drop_lock():
    try:
        with open(LOCK, "r", encoding="ascii") as f:
            if int(f.read().strip() or 0) == os.getpid():
                os.remove(LOCK)
    except Exception:
        pass



def log(msg):
    line = "%s  %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line)
    except Exception:
        pass


def inspect(hub):
    """返回 (models, missing, account, plan)"""
    port, csrf, _ = hub
    d = rm.rpc(port, csrf, "GetAvailableModels").get("response", {})
    models = d.get("models", {})
    missing = not any("neon" in k for k in models) or not any("hydrogen" in k for k in models)
    account = plan = ""
    try:
        us = rm.rpc(port, csrf, "GetUserStatus").get("userStatus", {})
        account = us.get("email", "")
        plan = (us.get("planStatus", {}).get("planInfo", {}) or {}).get("planName", "")
    except Exception:
        pass
    return len(models), missing, account, plan


def auth_ok(hub):
    port, csrf, _ = hub
    try:
        return bool(rm.rpc(port, csrf, "GetAuthStatus", timeout=10).get("authResult", {}).get("hasValidAuth"))
    except Exception:
        return False


def restart_agy(old_pid):
    subprocess.run(["taskkill", "/IM", "agy.exe", "/F"], capture_output=True,
                   creationflags=0x08000000)
    for _ in range(30):
        time.sleep(1)
        hub = rm.active_hub()
        if hub and hub[2] != old_pid:
            time.sleep(5)  # 等它把登录态和目录拉完
            return hub
    return None


def main():
    check_only = "--check" in sys.argv
    auto = "--auto" in sys.argv
    minutes = 0
    if "--minutes" in sys.argv:
        try:
            minutes = int(sys.argv[sys.argv.index("--minutes") + 1])
        except (IndexError, ValueError):
            minutes = 0
    interval = 20
    if "--interval" in sys.argv:
        try:
            interval = max(5, int(sys.argv[sys.argv.index("--interval") + 1]))
        except (IndexError, ValueError):
            interval = 20

    if check_only:
        hub = rm.active_hub()
        if not hub:
            print("VERDICT: NO_HUB")
            return 2
        n, missing, account, plan = inspect(hub)
        print("账号 %s / %s / 模型 %d / 缺失=%s" % (account, plan or "?", n, missing))
        print("VERDICT: %s" % ("MODELS_MISSING" if missing else "PASS"))
        return 0 if not missing else 1

    if already_running():
        return 0
    write_lock()
    log("guard start (interval=%ss, minutes=%s, pid=%d, auto=%s)" % (interval, minutes or "unlimited", os.getpid(), auto))
    started = time.time()
    idle_rounds = 0
    heals = 0
    last_heal = 0.0
    backoff_until = 0.0

    while True:
        if minutes and (time.time() - started) > minutes * 60:
            log("guard exit: time limit reached")
            drop_lock()
            return 0
        hub = rm.active_hub()
        if not hub:
            idle_rounds += 1
            if idle_rounds >= 21:  # 约 7 分钟没有 agy，说明 IDE 关了
                log("guard exit: no hub for %d rounds" % idle_rounds)
                drop_lock()
                return 0
            time.sleep(interval)
            continue
        idle_rounds = 0

        try:
            if time.time() < backoff_until:
                time.sleep(interval)
                continue
            n, missing, account, plan = inspect(hub)
            if not missing:
                if heals:
                    log("OK  models=%d account=%s plan=%s" % (n, account, plan))
                heals = 0
                time.sleep(interval)
                continue

            if not auto:
                log("MODELS_MISSING models=%d account=%s plan=%s (read-only, no restart)" % (n, account, plan))
                time.sleep(300)
                continue

            # 缺失：只在"已登录且付费档"时动手，避免免费账号反复重启
            if not auth_ok(hub):
                log("skip: auth not valid yet")
                time.sleep(interval)
                continue
            if plan and plan not in PAID_PLANS:
                log("skip: plan=%s not paid (%d models)" % (plan, n))
                time.sleep(interval * 3)
                continue
            if time.time() - last_heal < COOLDOWN:
                time.sleep(interval)
                continue

            log("heal: models=%d account=%s plan=%s -> restart agy" % (n, account, plan))
            new_hub = restart_agy(hub[2])
            last_heal = time.time()
            if not new_hub:
                log("heal failed: agy did not come back")
                backoff_until = time.time() + 300
                continue
            n2, missing2, account2, plan2 = inspect(new_hub)
            if missing2:
                heals += 1
                log("still missing after heal: models=%d (attempt %d)" % (n2, heals))
                if heals >= MAX_HEALS:
                    log("backoff %ds after %d failed heals" % (BACKOFF, heals))
                    backoff_until = time.time() + BACKOFF
                    heals = 0
            else:
                heals = 0
                log("HEALED models=%d account=%s plan=%s" % (n2, account2, plan2))
        except Exception as e:  # noqa: BLE001
            log("round error: %s" % e)

        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
