#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""检查 / 修复 Antigravity 面板模型目录缺失（neon / hydrogen）。

用法:
    python tools/refresh_models.py          # 只检查
    python tools/refresh_models.py --fix    # 缺失时自动修复

修复动作:
    1) 先用 fix_agy.py 确认 agy 补丁在位（缺失就先补，防止重启后撞上升级替换）
    2) 结束 agy 进程，IDE 会自动重启它并重新拉取目录
    3) 复查

背景见 progress.md 2026-11-23 一节：登录瞬间抓目录会拿到基础集（26 个，无 neon/hydrogen），
重启 agy 后恢复。2026-11-25 又发现：重启 agy 可能触发自动升级到新版本，
新二进制没有补丁 → 资格判定失败 → 目录进一步缩水，所以重启前必须先校验补丁。
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

# 隐藏所有子进程的控制台窗口，避免后台守护每轮弹出黑色 cmd 窗口
CREATE_NO_WINDOW = 0x08000000

DAEMON_DIR = os.path.expandvars(r"%USERPROFILE%\.gemini\antigravity\daemon")
AGY = os.path.expandvars(r"%USERPROFILE%\.gemini\bin\agy.exe")
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fix_agy.py")
PROXY = (os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
         or "http://127.0.0.1:7893")


def listening_ports():
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, creationflags=CREATE_NO_WINDOW).stdout.decode("gbk", "replace")
    except Exception:
        return set()
    ports = set()
    for line in out.splitlines():
        if "LISTENING" in line:
            parts = line.split()
            if len(parts) >= 5:
                try:
                    ports.add(int(parts[1].split(":")[-1]))
                except ValueError:
                    pass
    return ports


def pid_alive(pid):
    try:
        out = subprocess.run(["tasklist", "/FI", "PID eq %s" % pid], capture_output=True, creationflags=CREATE_NO_WINDOW).stdout.decode("gbk", "replace")
        return str(pid) in out
    except Exception:
        return False


def active_hub():
    """返回 (port, csrf, pid)；按文件时间倒序挑第一个真正在监听且进程存活的。"""
    if not os.path.isdir(DAEMON_DIR):
        return None
    files = [os.path.join(DAEMON_DIR, f) for f in os.listdir(DAEMON_DIR) if f.startswith("hub_") and f.endswith(".json")]
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    ports = listening_ports()
    for f in files[:20]:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        port, pid = int(d.get("httpPort", 0)), d.get("pid")
        if port in ports and pid_alive(pid):
            return port, d.get("csrfToken", ""), pid
    return None


def rpc(port, csrf, method, timeout=25):
    req = urllib.request.Request(
        "http://127.0.0.1:%d/exa.language_server_pb.LanguageServerService/%s" % (port, method),
        data=b"{}",
        headers={"Content-Type": "application/json", "x-codeium-csrf-token": csrf},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def check(port, csrf):
    models = rpc(port, csrf, "GetAvailableModels").get("response", {}).get("models", {})
    neon = sorted(k for k in models if "neon" in k)
    hydro = sorted(k for k in models if "hydrogen" in k)
    who = {}
    try:
        who = rpc(port, csrf, "GetUserStatus").get("userStatus", {})
    except Exception:
        pass
    print("账号      : %s <%s>  %s" % (who.get("name", "?"), who.get("email", "?"),
                                     (who.get("planStatus", {}).get("planInfo", {}) or {}).get("planName", "?")))
    print("模型总数  : %d" % len(models))
    print("neon      : %d %s" % (len(neon), neon[:2]))
    print("hydrogen  : %d %s" % (len(hydro), hydro[:2]))
    # hydrogen 是关键（免费档可能没有 neon），只要有 hydrogen 就算目录正常
    return len(hydro) > 0


def ensure_patched():
    """复检 agy 补丁；缺失就补上，避免重启时撞上"自动升级换掉二进制"。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        p = subprocess.run([sys.executable, FIX, "--check"], capture_output=True,
                           env=env, creationflags=CREATE_NO_WINDOW)
        out = p.stdout.decode("utf-8", "replace")
    except Exception as e:
        print("[!] 无法运行 fix_agy.py --check: %s" % e)
        return
    if "已打补丁" in out:
        print("[OK] agy 补丁在位")
        return
    print("[..] agy 补丁缺失，正在补 ...")
    try:
        p = subprocess.run([sys.executable, FIX], capture_output=True, env=env,
                           creationflags=CREATE_NO_WINDOW)
        msg = (p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")).strip().splitlines()
        print("[%s] %s" % ("OK" if p.returncode == 0 else "!", msg[-1] if msg else "无输出"))
    except Exception as e:
        print("[!] 补丁失败: %s" % e)


def restart_agy():
    old_pid = (active_hub() or (None, None, None))[2]
    subprocess.run(["taskkill", "/IM", "agy.exe", "/F"], capture_output=True,
                   creationflags=CREATE_NO_WINDOW)
    print("[..] 已结束 agy，等待 IDE 自动重启...")
    for _ in range(30):
        time.sleep(1)
        hub = active_hub()
        if hub and hub[2] != old_pid:
            time.sleep(3)  # 等它把 token / 目录就绪
            return hub
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix", action="store_true", help="缺失时自动修复")
    args = ap.parse_args()

    hub = active_hub()
    if not hub:
        print("VERDICT: NO_HUB（IDE 没开，或 agy 没起来）")
        return 2
    port, csrf, _ = hub
    print("hub       : 127.0.0.1:%d" % port)
    ok = check(port, csrf)
    if ok:
        print("VERDICT: PASS")
        return 0
    if not args.fix:
        print("VERDICT: MODELS_MISSING（加 --fix 自动修复）")
        return 1

    ensure_patched()

    hub = restart_agy()
    if not hub:
        print("VERDICT: RESTART_FAILED")
        return 3
    print("[OK] 新 hub 127.0.0.1:%d" % hub[0])
    ok = check(hub[0], hub[1])
    print("VERDICT: %s" % ("PASS" if ok else "STILL_MISSING"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
