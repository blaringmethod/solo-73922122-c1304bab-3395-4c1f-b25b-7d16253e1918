#!/usr/bin/env python3
"""交付实测脚本：对运行中的服务打关键请求并断言。

用法：
    python3 scripts/smoke_test.py                 # 默认 http://127.0.0.1:8000
    BASE_URL=http://127.0.0.1:8011 python3 scripts/smoke_test.py

只依赖标准库。退出码 0 表示全部关键断言通过。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
PASS = 0


def call(method: str, path: str, body=None, allow_fail: bool = False):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if allow_fail:
            return e.code, json.loads(e.read().decode("utf-8"))
        raise


def check(name: str, cond: bool, extra: str = "") -> None:
    global PASS
    if not cond:
        print(f"  ✗ {name} {extra}")
        sys.exit(1)
    PASS += 1
    print(f"  ✓ {name}")


def main() -> None:
    print(f"[smoke] target = {BASE}")

    s, h = call("GET", "/health")
    check("GET /health 200 ok", s == 200 and h["status"] == "ok")

    s, d = call("GET", "/api/artworks/current")
    check("内置演示稿 9 条刀线", s == 200 and d["line_count"] == 9)
    check("识别共边 L2", "L2" in d["shared_lines"], str(d["shared_lines"]))

    # ---- 共边续切 ----
    s, d = call("POST", "/api/demo/shared-edge")
    check("共边演示脚本 200", s == 200)
    p = d["plan"]
    ids = [x["line_id"] for x in p["steps"]]
    check("共边 L2 只出现一次", ids.count("L2") == 1, str(ids))
    check("6 条未切线全部排入", len(ids) == 6 and len(set(ids)) == 6, str(ids))
    check("最优额外起刀 = 2", p["extra_starts"] == 2, str(p["extra_starts"]))
    check("首步从刀尖 2 接切",
          p["steps"][0]["start"] == 2 and p["steps"][0]["start_required"] is False)
    # 重报记录
    dup = [x for x in d["operator_log"] if x["duplicate"]]
    check("包含一次同线重报且刀尖仍为 2",
          len(dup) == 1 and dup[0]["current_tip"] == 2)

    # ---- 手工重放：重报刀尖不变 ----
    call("POST", "/api/reset", {})
    call("POST", "/api/reports", {"line_id": "L1", "retract_end": 2})
    s, r = call("POST", "/api/reports", {"line_id": "L1", "retract_end": 1})
    check("同线重报 duplicate=true", r["duplicate"] is True)
    check("重报后刀尖不变 (=2)", r["current_tip"] == 2, str(r["current_tip"]))

    # ---- 误切受阻 ----
    s, d = call("POST", "/api/demo/miscut")
    p = d["plan"]
    check("误切后 blocked=true", p["blocked"] is True)
    check("指出受阻纸样 A（甲件）",
          any(b["piece_id"] == "A" for b in p["blocked_pieces"]))
    check("缺失镂空为 L8",
          "L8" in (p["blocked_pieces"][0].get("missing_hole_lines") or []))
    check("停发刀路 steps=[]", p["steps"] == [] and p["toolpath_issued"] is False)
    s, st = call("GET", "/api/state")
    check("4 条实切记录保留", st["cut_count"] == 4 and len(st["report_events"]) == 4)
    s, p2 = call("GET", "/api/plan")
    check("再次查询仍受阻且无刀路", p2["blocked"] is True and p2["steps"] == [])

    # ---- 200 条上限 ----
    body = {"lines": [{"id": i, "endpoints": [2 * i - 1, 2 * i]} for i in range(1, 202)]}
    s, e = call("POST", "/api/artworks", body, allow_fail=True)
    check("201 条刀线被拒 (422)", s == 422 and "200" in e["error"])

    # ---- 大稿：先暂停、切镂空、再恢复发刀路 ----
    s, d = call("GET", "/api/plan?artwork_id=large-grid")
    check("大稿未切镂空时暂停发刀路",
          s == 200 and d["status"] == "constraint_exceeds_limit"
          and d["toolpath_issued"] is False and d["steps"] == [],
          f"status={d.get('status')} steps={len(d.get('steps') or [])}")
    check("大稿列出 20 件工序限制纸样",
          len(d["constraint_pieces"]) == 20, str(len(d["constraint_pieces"])))

    s, demo = call("POST", "/api/demo/large-holes-first")
    a = demo["after_holes"]
    check("大稿切完镂空后恢复发刀路",
          s == 200 and a["status"] == "ok" and a["toolpath_issued"] is True,
          str(a.get("status")))
    check("恢复后剩余 49 条且线性求解",
          a["remaining_lines"] == 49 and a["algorithm"] == "linear-euler-trails",
          f"{a.get('remaining_lines')} / {a.get('algorithm')}")
    check("大稿额外起刀 = 7", a["extra_starts"] == 7, str(a["extra_starts"]))
    check("镂空上报均照常入库", demo["state"]["cut_count"] == 20,
          str(demo["state"]["cut_count"]))
    # 恢复后每条未切线只出现一次
    ids = [x["line_id"] for x in demo["plan"]["steps"]]
    check("恢复刀路每条未切线只走一次",
          len(ids) == 49 and len(set(ids)) == 49, str(len(ids)))
    tip = demo["plan"]["current_tip"]
    cost = 0
    for x in demo["plan"]["steps"]:
        if tip is None or str(tip) != str(x["start"]):
            cost += 1
        tip = x["end"]
    check("起刀次数与逐步方向自洽", cost == demo["plan"]["extra_starts"],
          f"{cost} vs {demo['plan']['extra_starts']}")
    call("POST", "/api/demo/reset-large", {})

    # ---- 无状态直算 ----
    s, p = call("POST", "/api/plan", {
        "lines": [
            {"id": "a", "endpoints": [1, 2]},
            {"id": "b", "endpoints": [2, 3]},
        ],
        "current_tip": 1,
    })
    check("POST /api/plan 直算相连两线 0 起刀",
          s == 200 and p["extra_starts"] == 0, str(p.get("extra_starts")))

    # 还原到干净演示态
    call("POST", "/api/reset", {})
    print(f"\n[smoke] ALL {PASS} CHECKS PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"\n[smoke] FAILED: {exc!r}", file=sys.stderr)
        sys.exit(1)
