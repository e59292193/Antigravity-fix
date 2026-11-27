#!/usr/bin/env python3
"""Block agy self-update by pointing releaseBaseUrl at an unreachable endpoint.

Why: every agy auto-upgrade replaces the whole binary, wiping the eligibility
patch (seen at 1.5.9 -> 1.5.10 -> 1.5.12 -> 1.5.16 -> 1.5.18). Read-only bits
do not stop an in-place replace; an unreachable update source does.

Usage:
  python lock_agy_update.py --check
  python lock_agy_update.py --apply
  python lock_agy_update.py --restore
"""
import argparse
import json
import os
import shutil
import stat
import sys

HOME = os.path.expanduser("~")
VER = os.path.join(HOME, ".gemini", "bin", "agy.version.json")
BAK = VER + ".orig"

DEAD_URL = "http://127.0.0.1:1/agy-update-disabled"


def load():
    with open(VER, encoding="utf8") as f:
        return json.load(f)


def save(info):
    tmp = VER + ".tmp"
    with open(tmp, "w", encoding="utf8") as f:
        json.dump(info, f, indent=2)
    os.replace(tmp, VER)


def clear_readonly(path):
    if os.path.exists(path):
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)


def set_readonly(path):
    if os.path.exists(path):
        os.chmod(path, stat.S_IREAD)


def check(info):
    url = info.get("releaseBaseUrl", "")
    locked = url.startswith("http://127.0.0.1") or "disabled" in url
    ro = not (os.stat(VER).st_mode & stat.S_IWRITE)
    print("version.json :", VER)
    print("agy version  :", info.get("version"))
    print("releaseBaseUrl:", url)
    print("已锁定更新    :", "YES" if locked else "NO")
    print("文件只读      :", "YES" if ro else "NO")
    print("VERDICT      :", "LOCKED" if (locked and ro) else "NOT-LOCKED")
    return 0 if (locked and ro) else 1


def apply():
    if not os.path.isfile(VER):
        print("找不到", VER)
        return 2
    if not os.path.isfile(BAK):
        shutil.copy2(VER, BAK)
        print("已备份原始版本文件 ->", BAK)
    clear_readonly(VER)
    info = load()
    old = info.get("releaseBaseUrl", "")
    info["releaseBaseUrl"] = DEAD_URL
    save(info)
    set_readonly(VER)
    print("releaseBaseUrl:", old)
    print("           ->", DEAD_URL)
    print("已设为只读。agy 之后无法再拉取更新包。")
    return 0


def restore():
    if not os.path.isfile(BAK):
        print("没有备份可还原")
        return 2
    clear_readonly(VER)
    shutil.copy2(BAK, VER)
    set_readonly(VER)
    print("已从备份还原 version.json 并保持只读")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--restore", action="store_true")
    a = ap.parse_args()
    if a.apply:
        return apply()
    if a.restore:
        return restore()
    if not os.path.isfile(VER):
        print("找不到", VER)
        return 2
    return check(load())


if __name__ == "__main__":
    sys.exit(main())
