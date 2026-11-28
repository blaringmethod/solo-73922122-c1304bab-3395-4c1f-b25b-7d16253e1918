"""首次启动写入的演示图稿与一键演示脚本。

小稿拓扑（端点只有编号，不依赖坐标）::

        1 ──L1── 2 ──L5── 5
        │        │        │
       L4       L2 共边   L6
        │        │        │
        4 ──L3── 3 ──L7── 6

    甲件外廓 = L1 L2 L3 L4（方形），镂空 = L8（端点 7-8）
    乙件外廓 = L2 L5 L6 L7（方形），镂空 = L9（端点 9-10）

L2(2-3) 是甲乙共边，全局只有一条刀线，只切一次。合计 9 条刀线（≤ 200 上限）。

大稿（``large-grid``）是 5 列 × 4 行的纸样网格，共 20 件、69 条刀线：
外廓横竖边相邻共用，每件另有 1 条独立镂空。用于演示「剩余 > 14 条且仍有
纸样同时待切外廓与镂空 → 暂停发刀路；先切完所有镂空后恢复发刀路」。
"""

from __future__ import annotations

from typing import Any

from . import service

DEFAULT_ARTWORK_ID = "default"
LARGE_ARTWORK_ID = "large-grid"

DEMO_ARTWORK: dict[str, Any] = {
    "id": DEFAULT_ARTWORK_ID,
    "name": "双件共边演示图稿",
    "lines": [
        {"id": "L1", "endpoints": [1, 2]},
        {"id": "L2", "endpoints": [2, 3]},    # 甲乙共边
        {"id": "L3", "endpoints": [3, 4]},
        {"id": "L4", "endpoints": [4, 1]},
        {"id": "L5", "endpoints": [2, 5]},
        {"id": "L6", "endpoints": [5, 6]},
        {"id": "L7", "endpoints": [6, 3]},
        {"id": "L8", "endpoints": [7, 8]},    # 甲件镂空
        {"id": "L9", "endpoints": [9, 10]},   # 乙件镂空
    ],
    "pieces": [
        {
            "id": "A",
            "name": "甲件",
            "outer_lines": ["L1", "L2", "L3", "L4"],
            "hole_lines": ["L8"],
        },
        {
            "id": "B",
            "name": "乙件",
            "outer_lines": ["L2", "L5", "L6", "L7"],
            "hole_lines": ["L9"],
        },
    ],
}


def build_large_grid_artwork(rows: int = 4, cols: int = 5) -> dict[str, Any]:
    """构造 rows × cols 件纸样的大稿：外廓网格共边、每件一条独立镂空。

    顶点 ``(r, c)`` 编号为 ``r * (cols + 1) + c + 1``；水平外廓边编号
    ``H{r}_{c}``，垂直外廓边编号 ``V{r}_{c}``，每件镂空线 ``K{r}_{c}``
    （端点使用独立的编号空间）。相邻纸样共享外廓线，全局每条线只定义一次。
    默认 4 行 × 5 列：横外廓边 (rows+1)×cols = 25，竖外廓边
    rows×(cols+1) = 24，镂空 20，合计 69 条刀线、20 件纸样。
    """
    lines: list[dict[str, Any]] = []
    pieces: list[dict[str, Any]] = []
    vertex_count = (rows + 1) * (cols + 1)

    def vid(r: int, c: int) -> int:
        return r * (cols + 1) + c + 1

    for r in range(rows + 1):
        for c in range(cols):
            lines.append({"id": f"H{r}_{c}", "endpoints": [vid(r, c), vid(r, c + 1)]})
    for r in range(rows):
        for c in range(cols + 1):
            lines.append({"id": f"V{r}_{c}", "endpoints": [vid(r, c), vid(r + 1, c)]})

    for r in range(rows):
        for c in range(cols):
            hole_id = f"K{r}_{c}"
            hole_end = vertex_count + r * cols + c + 1
            lines.append({"id": hole_id, "endpoints": [hole_end, hole_end + 1000]})
            pieces.append(
                {
                    "id": f"P{r}{c}",
                    "name": f"第{r + 1}行第{c + 1}列",
                    "outer_lines": [
                        f"H{r}_{c}", f"H{r + 1}_{c}", f"V{r}_{c}", f"V{r}_{c + 1}"
                    ],
                    "hole_lines": [hole_id],
                }
            )

    return {
        "id": LARGE_ARTWORK_ID,
        "name": f"{cols}×{rows} 纸样大稿（{len(pieces)} 件 / {len(lines)} 条刀线）",
        "lines": lines,
        "pieces": pieces,
    }


def ensure_seed() -> None:
    """确保内置演示稿存在；不破坏调用方已切换的 current 图稿指针。"""
    from .artwork import parse_artwork

    for payload in (DEMO_ARTWORK, build_large_grid_artwork()):
        aid = str(payload["id"])
        if service.db.load_artwork_payload(aid) is None:
            art = parse_artwork(payload, artwork_id=aid)
            service.db.save_artwork(
                art.id,
                art.name,
                art.raw if art.raw else payload,
                set_current=False,
            )

    if service.db.get_current_artwork_id() is None:
        service.db.set_current_artwork(DEFAULT_ARTWORK_ID)


def _report(line_id: str, end: Any) -> dict[str, Any]:
    resp = service.report_cut(
        {"artwork_id": DEFAULT_ARTWORK_ID, "line_id": line_id, "retract_end": end}
    )
    # 精简上报响应，便于演示输出
    return {
        "line_id": resp["line_id"],
        "retract_end": resp["retract_end"],
        "duplicate": resp["duplicate"],
        "endpoint_conflict": resp["endpoint_conflict"],
        "current_tip": resp["current_tip"],
        "blocked": resp["blocked"],
        "new_blocked_pieces": resp["new_blocked_pieces"],
    }


def run_shared_edge_demo() -> dict[str, Any]:
    """共边续切 + 同线重报刀尖不变。"""
    ensure_seed()
    service.reset(DEFAULT_ARTWORK_ID)

    log: list[dict[str, Any]] = []
    # 先正确切完甲件镂空 L8（任意方向，报收刀端 8）
    log.append(_report("L8", 8))
    # 沿 4 -> 1 -> 2 连续接切 L4、L1，刀尖最后停在 2
    log.append(_report("L4", 1))
    log.append(_report("L1", 2))
    # 操作员/网络重报 L1，且收刀端写成另一端 1：刀尖必须仍是 2
    log.append(_report("L1", 1))

    plan = service.stored_plan(DEFAULT_ARTWORK_ID)
    state = service.state_view(DEFAULT_ARTWORK_ID)
    return {
        "scenario": "shared-edge-resume",
        "title": "共边续切：甲件镂空先切，外廓切了一半，L1 被重报一次",
        "artwork": DEMO_ARTWORK,
        "operator_log": log,
        "key_points": [
            "L2 是甲乙共边，全图只有一条，续切顺序中最多出现一次",
            "最后一条是 L1 的重复上报，duplicate=true，current_tip 仍为 2",
            "从刀尖 2 出发，/api/plan 给出额外起刀最少的方向序列",
        ],
        "state": state,
        "plan": plan,
    }


def _piece_hole_reports(art) -> list[dict[str, Any]]:
    """按纸样顺序给出一条条“切镂空线”的上报（线号 + 收刀端）。"""
    out: list[dict[str, Any]] = []
    for p in art.pieces:
        for hk in p.hole_keys:
            ln = art.line_by_key[hk]
            out.append({"line_id": ln.id, "retract_end": ln.v})
    return out


def run_large_constraint_demo() -> dict[str, Any]:
    """大稿：先查刀路被暂停 → 先切镂空 → 恢复发刀路 → 收尾外廓。"""
    from .artwork import parse_artwork

    ensure_seed()
    payload = build_large_grid_artwork()
    art = parse_artwork(payload, artwork_id=LARGE_ARTWORK_ID)
    service.reset(LARGE_ARTWORK_ID)

    before = service.stored_plan(LARGE_ARTWORK_ID)

    hole_reports = _piece_hole_reports(art)
    log: list[dict[str, Any]] = []
    for i, rep in enumerate(hole_reports, start=1):
        resp = service.report_cut({"artwork_id": LARGE_ARTWORK_ID, **rep})
        log.append(
            {
                "line_id": resp["line_id"],
                "retract_end": resp["retract_end"],
                "duplicate": resp["duplicate"],
                "current_tip": resp["current_tip"],
                "blocked": resp["blocked"],
                "plan_status": resp["plan"]["status"],
                "toolpath_issued": resp["plan"]["toolpath_issued"],
            }
        )

    after = service.stored_plan(LARGE_ARTWORK_ID)
    state = service.state_view(LARGE_ARTWORK_ID)
    return {
        "scenario": "large-artwork-holes-first-resume",
        "title": (
            "大稿先切镂空再领刀路：剩余 69 条且 20 件同时待切外廓+镂空 → "
            "暂停发刀路；切完 20 条镂空后恢复发刀路"
        ),
        "artwork_id": LARGE_ARTWORK_ID,
        "line_count": len(art.lines),
        "piece_count": len(art.pieces),
        "before_holes": {
            "status": before["status"],
            "toolpath_issued": before["toolpath_issued"],
            "paused": before["paused"],
            "remaining_lines": before["remaining_lines"],
            "constraint_piece_count": len(before["constraint_pieces"]),
            "constraint_pieces": before["constraint_pieces"],
            "extra_starts": before["extra_starts"],
            "algorithm": before["algorithm"],
        },
        "operator_log": log,
        "after_holes": {
            "status": after["status"],
            "toolpath_issued": after["toolpath_issued"],
            "paused": after["paused"],
            "remaining_lines": after["remaining_lines"],
            "extra_starts": after["extra_starts"],
            "algorithm": after["algorithm"],
            "first_steps": after["steps"][:5],
        },
        "state": state,
        "plan": after,
        "key_points": [
            "大稿 20 件 / 69 条刀线，超过精确求解的 14 条上限",
            "初始每件都同时有待切外廓与镂空：列出 20 件并暂停发刀路（steps 为空）",
            "每条镂空上报都照常入库；回执里 plan 按当前进度重新规划",
            "20 条镂空切完后不存在“同时待切外廓+镂空”的纸样，"
            "严格按 O(剩余线数) 的线性欧拉迹构造恢复发刀路",
            "剩余外廓为共边网格：边界上 14 个奇度端点自然分成 7 条欧拉迹，"
            "即额外起刀 7 次（若刀尖正好落在某个奇度端点可减为 6 次）",
        ],
    }


def run_miscut_demo() -> dict[str, Any]:
    """误切：漏切镂空，直接连续切完甲件外廓 → 脱落受阻、停发刀路。"""
    ensure_seed()
    service.reset(DEFAULT_ARTWORK_ID)

    log: list[dict[str, Any]] = []
    # 沿 1 -> 2 -> 3 -> 4 -> 1 一刀接一刀切完甲件外廓（含共边 L2）
    for line_id, end in [("L1", 2), ("L2", 3), ("L3", 4), ("L4", 1)]:
        log.append(_report(line_id, end))

    plan = service.stored_plan(DEFAULT_ARTWORK_ID)
    state = service.state_view(DEFAULT_ARTWORK_ID)
    return {
        "scenario": "miscut-detached-with-holes-left",
        "title": "误切：未切甲件镂空 L8，先把甲件外廓 L1-L4 全部切完",
        "artwork": DEMO_ARTWORK,
        "operator_log": log,
        "key_points": [
            "最后一刀 L4 使甲件外廓全部切完，甲件脱落，但镂空 L8 未切",
            "四条实切上报与事件全部保留在 SQLite，不回滚",
            "/api/plan 返回 blocked=true、指出甲件、steps=[]（停发刀路）",
            "调用 POST /api/reset 可清空实切进度后重新演示",
        ],
        "state": state,
        "plan": plan,
    }
