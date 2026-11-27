#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""给 Antigravity IDE 的 main.js 打登录资格补丁（IDE 升级后会被覆盖，需重打）。

用法:
    python tools/patch_ide.py            # 默认安装目录 D:\\APP\\Antigravity IDE
    python tools/patch_ide.py --dir "D:\\APP\\AG-IDE"
    python tools/patch_ide.py --check    # 只检查，不改

补丁（对应 confirmUserForService 里的消费者分支）:
    A: const s=!!r||!i,            -> const s=!!r||!i||!!n?.currentTier,
       （已有 standard-tier 正式资格即视为合格，不被 free-tier 地区限制拦下）
    B: if(s){await ...onboardUser("free-tier",t),
       -> if(s){n?.currentTier||await ...onboardUser("free-tier",t),
       （已有 currentTier 时跳过 free-tier 注册）

背景见 progress.md 2026-10-20 / 2026-11-16 两节：Google 对 free-tier 返回
UNSUPPORTED_LOCATION，IDE 却把 free-tier 当作消费者登录的硬门槛。
"""
import argparse
import os
import shutil
import subprocess
import sys

DEFAULT_DIR = r"D:\APP\Antigravity IDE"

PATCH_A_OLD = "const s=!!r||!i,"
PATCH_A_NEW = "const s=!!r||!i||!!n?.currentTier,"
PATCH_B_OLD = 'if(s){await this._cloudCodeMainService.onboardUser("free-tier",t),'
PATCH_B_NEW = 'if(s){n?.currentTier||await this._cloudCodeMainService.onboardUser("free-tier",t),'


def main_js(install_dir):
    return os.path.join(install_dir, "resources", "app", "out", "main.js")


def status(text):
    a = text.count(PATCH_A_NEW)
    b = text.count(PATCH_B_NEW)
    a_old = text.count(PATCH_A_OLD)
    b_old = text.count(PATCH_B_OLD)
    return a, b, a_old, b_old


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DEFAULT_DIR)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    path = main_js(args.dir)
    if not os.path.isfile(path):
        print("[!] 找不到 %s" % path)
        return 2

    text = open(path, encoding="utf-8", errors="surrogateescape").read()
    a, b, a_old, b_old = status(text)
    print("main.js   : %s (%d 字节)" % (path, os.path.getsize(path)))
    print("补丁A     : %s" % ("已打" if a else ("可打(%d处)" % a_old if a_old else "锚点未找到")))
    print("补丁B     : %s" % ("已打" if b else ("可打(%d处)" % b_old if b_old else "锚点未找到")))

    if a and b:
        print("VERDICT: PATCHED")
        return 0
    if args.check:
        print("VERDICT: NOT_PATCHED")
        return 1
    if not a_old or not b_old:
        print("VERDICT: ANCHOR_MISSING（新版本代码结构变了，需要重新定位）")
        return 3

    bak = path + ".bak"
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
        print("[OK] 备份 -> %s" % bak)

    new = text.replace(PATCH_A_OLD, PATCH_A_NEW, 1)
    new = new.replace(PATCH_B_OLD, PATCH_B_NEW, 1)
    open(path, "w", encoding="utf-8", errors="surrogateescape", newline="").write(new)

    # 语法校验（node --check 会把 main.js 当 CommonJS 解析）
    try:
        p = subprocess.run(["node", "--check", path], capture_output=True)
        if p.returncode != 0:
            shutil.copy2(bak, path)
            print("[!] 语法校验失败，已回滚:\n%s" % p.stderr.decode("utf-8", "replace")[:800])
            return 4
        print("[OK] node --check 通过")
    except FileNotFoundError:
        print("[..] 没找到 node，跳过语法校验")

    a, b, _, _ = status(open(path, encoding="utf-8", errors="surrogateescape").read())
    print("VERDICT: %s" % ("PATCHED" if (a and b) else "FAILED"))
    return 0 if (a and b) else 4


if __name__ == "__main__":
    sys.exit(main())
