"""最少额外起刀的续切顺序 / 方向规划（大稿线性路径 + 小规模精确路径）。

建模
----
- 刀线是无向边，方向（起刀端→收刀端）可任选；
- 续切开始前刀尖位于 ``tip_key``（上次实切的收刀端），未动刀时为 ``None``；
- 下一条线的起刀端等于当前刀尖 → 接切，不起刀（代价 0）；
  否则需要一次额外起刀（代价 1）；未动刀时首刀恒计 1；
- 工艺约束：每件纸样的镂空线必须在其外廓“最后一条线”之前全部切完
  （外廓一旦全部切完纸样就脱落）。允许先切部分外廓。

两条求解路径
------------
1. **无约束（线性）**：当没有任何纸样同时还有待切外廓线与待切镂空线时，
   剩余刀线之间不存在工序先后限制，问题等价于“用最少条欧拉迹覆盖剩余边”。
   每个连通分量的最少迹数为 ``max(1, 奇度点数/2)``；若刀尖落在某分量内，
   且该点在该分量中是奇度点（或该分量全为偶度），则可让首迹从刀尖起步，
   总起刀数再减 1。用 Hierholzer + 奇度点配对构造，**时间与工作内存均为
   O(剩余线数 + 端点数)**，200 条刀线也毫秒级完成。
2. **有约束且剩余 ≤ 14（精确）**：沿用子集 DP，求全稿精确最优顺序与方向。
   剩余 > 14 时不硬算：列出“同时待切外廓+镂空”的纸样并暂停发刀路，
   提示先切这些镂空（工序限制解除）后即可恢复。

物理闭锁（纸样已脱落但镂空未切完）优先于以上两条：一旦闭锁即停发刀路。
"""

from __future__ import annotations

from array import array
from typing import Any

from .artwork import Artwork
from .status import all_piece_statuses

_INF = 255
MAX_EXACT_REMAINING = 14


# --------------------------------------------------------------------------- #
# 公共辅助
# --------------------------------------------------------------------------- #

def _feasibility_masks(art: Artwork) -> tuple[list[int], list[int]]:
    """每件纸样的外廓 / 镂空全局位掩码。"""
    key_to_idx = {ln.key: i for i, ln in enumerate(art.lines)}
    outer_masks: list[int] = []
    hole_masks: list[int] = []
    for p in art.pieces:
        om = 0
        hm = 0
        for k in p.outer_keys:
            if k in key_to_idx:
                om |= 1 << key_to_idx[k]
        for k in p.hole_keys:
            if k in key_to_idx:
                hm |= 1 << key_to_idx[k]
        if om:
            outer_masks.append(om)
            hole_masks.append(hm)
    return outer_masks, hole_masks


def _pending_constraint_pieces(
    art: Artwork, cut_keys: set[str]
) -> list[dict[str, Any]]:
    """仍同时有待切外廓线和待切镂空线的纸样（工序先后限制的来源）。"""
    out: list[dict[str, Any]] = []
    for p in art.pieces:
        rem_outer = [k for k in p.outer_keys if k not in cut_keys]
        rem_hole = [k for k in p.hole_keys if k not in cut_keys]
        if rem_outer and rem_hole:
            out.append(
                {
                    "piece_id": p.id,
                    "name": p.name,
                    "remaining_outer_lines": [
                        art.line_by_key[k].id for k in rem_outer if k in art.line_by_key
                    ],
                    "remaining_hole_lines": [
                        art.line_by_key[k].id for k in rem_hole if k in art.line_by_key
                    ],
                    "outer_remaining_count": len(rem_outer),
                    "hole_remaining_count": len(rem_hole),
                }
            )
    return out


def _emit(
    art: Artwork,
    directed: list[tuple[int, str, str, Any, Any]],
    tip_key: str | None,
) -> dict[str, Any]:
    """把有向刀线序列转成步骤 / 顺序 / 方向，并逐 step 重算起刀标记。"""
    line_objs = art.lines
    steps: list[dict[str, Any]] = []
    order: list[Any] = []
    directions: dict[str, list[Any]] = {}
    direction_list: list[list[Any]] = []
    cumulative = 0
    tip_before_key = tip_key

    for idx, (gi, s_key, e_key, s_val, e_val) in enumerate(directed, start=1):
        ln = line_objs[gi]
        need_start = tip_before_key != s_key
        if need_start:
            cumulative += 1
        orientation = "forward" if s_key == ln.u_key else "reverse"
        steps.append(
            {
                "order": idx,
                "line_id": ln.id,
                "id": ln.id,
                "start": s_val,
                "end": e_val,
                "start_endpoint": s_val,
                "end_endpoint": e_val,
                "retract_end": e_val,
                "retract_endpoint": e_val,
                "direction": [s_val, e_val],
                "from": s_val,
                "to": e_val,
                "orientation": orientation,
                "need_start": need_start,
                "start_required": need_start,
                "continuous": not need_start,
                "chained": not need_start,
                "start_number_after_step": cumulative,
            }
        )
        order.append(ln.id)
        directions[str(ln.id)] = [s_val, e_val]
        direction_list.append([s_val, e_val])
        tip_before_key = e_key

    return {
        "steps": steps,
        "sequence": steps,
        "order": order,
        "line_order": order,
        "directions": directions,
        "direction_list": direction_list,
        "cost": cumulative,
    }


# --------------------------------------------------------------------------- #
# 线性路径：无工序先后限制时的最少欧拉迹覆盖（O(V+E)）
# --------------------------------------------------------------------------- #

def _plan_linear(
    art: Artwork, remaining: list[int], tip_key: str | None
) -> tuple[list[tuple[int, str, str, Any, Any]], int, dict[str, Any]]:
    """构造最少起刀的顺序与方向；时间 / 内存随剩余线数线性增长。

    数据结构只与剩余边 / 端点规模成正比：不做 ``2^n``，也不按分量复制
    全图。每个连通分量单独建局部邻接表，Hierholzer 总代价 O(V+E)。
    """
    line_objs = art.lines

    # -- 建图：端点 key -> 顶点下标 --
    vkey_of: list[str] = []
    vmap: dict[str, int] = {}
    adj: list[list[int]] = []
    eu: list[int] = []
    ev: list[int] = []
    line_of_edge: list[int] = []

    def vget(key: str) -> int:
        idx = vmap.get(key)
        if idx is None:
            idx = len(vkey_of)
            vmap[key] = idx
            vkey_of.append(key)
            adj.append([])
        return idx

    for gi in remaining:
        ln = line_objs[gi]
        u = vget(ln.u_key)
        v = vget(ln.v_key)
        eid = len(eu)
        eu.append(u)
        ev.append(v)
        line_of_edge.append(gi)
        adj[u].append(eid)
        adj[v].append(eid)  # 自环加入两次，度数计 2

    v_count = len(vkey_of)
    edge_count = len(eu)

    deg = [0] * v_count
    for eid in range(edge_count):
        deg[eu[eid]] += 1
        deg[ev[eid]] += 1

    # -- 连通分量；每条真实边归入其分量（只统计一次）--
    comp = [-1] * v_count
    comps: list[dict[str, Any]] = []
    for start_v in range(v_count):
        if not adj[start_v] or comp[start_v] >= 0:
            continue
        cid = len(comps)
        stack = [start_v]
        comp[start_v] = cid
        verts: list[int] = []
        odds: list[int] = []
        while stack:
            x = stack.pop()
            verts.append(x)
            if deg[x] & 1:
                odds.append(x)
            for eid in adj[x]:
                w = ev[eid] if eu[eid] == x else eu[eid]
                if comp[w] < 0:
                    comp[w] = cid
                    stack.append(w)
        comps.append({"verts": verts, "odds": odds})

    comp_edges: list[list[int]] = [[] for _ in comps]
    for eid in range(edge_count):
        comp_edges[comp[eu[eid]]].append(eid)

    trail_total = sum(max(1, len(c["odds"]) // 2) for c in comps)

    # -- 刀尖能否免费起一刀 --
    tip_v: int | None = None
    if tip_key is not None and tip_key in vmap:
        cand = vmap[tip_key]
        if adj[cand]:
            tip_v = cand
    free_comp: int | None = None
    if tip_v is not None:
        cid = comp[tip_v]
        # 奇度点必是某条迹的端点；全偶分量可把欧拉回路原地旋转
        if not comps[cid]["odds"] or (deg[tip_v] & 1):
            free_comp = cid

    expected_cost = trail_total - (1 if free_comp is not None else 0)

    ordered: list[tuple[int, str, str, Any, Any]] = []
    comp_meta: list[dict[str, Any]] = []

    order_cids = list(range(len(comps)))
    if free_comp is not None:
        order_cids.remove(free_comp)
        order_cids.insert(0, free_comp)

    for cid in order_cids:
        cinfo = comps[cid]
        odds: list[int] = cinfo["odds"]
        is_free = cid == free_comp and tip_v is not None

        # -- 局部图：只包含本分量的边 --
        local_eids = comp_edges[cid]              # 全局边号
        local_adj: dict[int, list[int]] = {x: [] for x in cinfo["verts"]}
        local_eu: list[int] = []
        local_ev: list[int] = []
        local_gid: list[int] = []                 # 局部边 -> 全局边号（人工边为 -1）
        artificial: list[bool] = []
        for gid in local_eids:
            u, v = eu[gid], ev[gid]
            leid = len(local_eu)
            local_eu.append(u)
            local_ev.append(v)
            local_gid.append(gid)
            artificial.append(False)
            local_adj[u].append(leid)
            local_adj[v].append(leid)  # 自环两端都在同一点，加两次

        for i in range(0, len(odds) - 1, 2):
            a, b = odds[i], odds[i + 1]
            leid = len(local_eu)
            local_eu.append(a)
            local_ev.append(b)
            local_gid.append(-1)
            artificial.append(True)
            local_adj[a].append(leid)
            local_adj[b].append(leid)

        if is_free:
            start_v = tip_v  # type: ignore[assignment]
        elif odds:
            start_v = odds[0]
        else:
            start_v = cinfo["verts"][0]

        # -- Hierholzer（迭代，无递归）--
        used = [False] * len(local_eu)
        ptr = {x: 0 for x in cinfo["verts"]}
        stack_v = [start_v]
        stack_e: list[int] = []
        orient: dict[int, tuple[int, int]] = {}
        circuit: list[int] = []
        while stack_v:
            x = stack_v[-1]
            ax = local_adj[x]
            while ptr[x] < len(ax) and used[ax[ptr[x]]]:
                ptr[x] += 1
            if ptr[x] < len(ax):
                leid = ax[ptr[x]]
                used[leid] = True
                u, v = local_eu[leid], local_ev[leid]
                w = v if u == x else u
                orient[leid] = (x, w)
                stack_v.append(w)
                stack_e.append(leid)
            else:
                stack_v.pop()
                if stack_e:
                    circuit.append(stack_e.pop())
        circuit.reverse()

        # -- 以人工边为断点切分 --
        # 先把回路旋转到“某条人工边之后”，让首尾段正确合并成同一条迹。
        if not odds:
            trail_edges = [circuit]
        else:
            first_art = next(
                (i for i, leid in enumerate(circuit) if artificial[leid]), None
            )
            if first_art is None:  # 理论上不会发生
                trail_edges = [circuit]
            else:
                rotated = circuit[first_art + 1:] + circuit[: first_art + 1]
                trail_edges = []
                cur: list[int] = []
                for leid in rotated:
                    if artificial[leid]:
                        if cur:
                            trail_edges.append(cur)
                            cur = []
                    else:
                        cur.append(leid)
                if cur:
                    trail_edges.append(cur)

        def to_directed(trail: list[int]) -> list[tuple[int, str, str, Any, Any]]:
            out: list[tuple[int, str, str, Any, Any]] = []
            for leid in trail:
                gid = local_gid[leid]
                gi = line_of_edge[gid]
                ln = line_objs[gi]
                a, b = orient[leid]
                a_key = vkey_of[a]
                b_key = vkey_of[b]
                a_val = ln.u if a_key == ln.u_key else ln.v
                b_val = ln.v if b_key == ln.v_key else ln.u
                out.append((gi, a_key, b_key, a_val, b_val))
            return out

        trails_dir = [to_directed(tr) for tr in trail_edges if tr]

        # 需要从刀尖免费起刀：把“以刀尖为端点”的那条迹排到最前（必要时反向）
        if is_free and trails_dir:
            def begins_at_tip(tr):
                return bool(tr) and vmap[tr[0][1]] == tip_v

            def ends_at_tip(tr):
                return bool(tr) and vmap[tr[-1][2]] == tip_v

            chosen = next((i for i, tr in enumerate(trails_dir) if begins_at_tip(tr)), None)
            if chosen is not None:
                if chosen:
                    trails_dir.insert(0, trails_dir.pop(chosen))
            else:
                for i, tr in enumerate(trails_dir):
                    if ends_at_tip(tr):
                        rev = [
                            (gi, ek, sk, ev_, sv_)
                            for (gi, sk, ek, sv_, ev_) in reversed(tr)
                        ]
                        trails_dir[i] = rev
                        if i:
                            trails_dir.insert(0, trails_dir.pop(i))
                        break
                else:
                    # 全偶分量：start_v 已是刀尖，回路天然从刀尖起步；
                    # 仅当迹被反向时再在闭合环内旋转回刀尖（防御性）。
                    tr = trails_dir[0]
                    closed = len(tr) > 1 and vmap[tr[0][1]] == vmap[tr[-1][2]]
                    if closed:
                        for i, edge in enumerate(tr):
                            if vmap[edge[1]] == tip_v:
                                trails_dir[0] = tr[i:] + tr[:i]
                                break

        ordered.extend(x for tr in trails_dir for x in tr)

        comp_meta.append(
            {
                "component": cid,
                "vertices": len(cinfo["verts"]),
                "edges": len(local_eids),
                "odd_vertices": len(odds),
                "trails": len(trails_dir),
                "free_start": is_free,
            }
        )

    meta = {
        "algorithm": "linear-euler-trails",
        "remaining_edges": edge_count,
        "vertices": v_count,
        "components": len(comps),
        "trail_count": trail_total,
        "free_start": free_comp is not None,
        "expected_cost": expected_cost,
        "component_details": comp_meta,
        "complexity": "O(remaining_lines + endpoints)",
    }
    return ordered, expected_cost, meta


# --------------------------------------------------------------------------- #
# 精确路径：剩余 ≤ 14 且存在工序先后限制
# --------------------------------------------------------------------------- #

def _plan_exact(
    art: Artwork, remaining: list[int], cut_keys: set[str], tip_key: str | None
) -> tuple[list[tuple[int, str, str, Any, Any]] | None, dict[str, Any]]:
    key_to_idx = {ln.key: i for i, ln in enumerate(art.lines)}

    cut_mask = 0
    for k in cut_keys:
        if k in key_to_idx:
            cut_mask |= 1 << key_to_idx[k]

    m = len(remaining)
    line_objs = art.lines

    # 顶点只取“剩余线涉及的端点”，状态空间压到 2^m × (2m+1)
    vmap: dict[str, int] = {}
    for gi in remaining:
        ln = line_objs[gi]
        if ln.u_key not in vmap:
            vmap[ln.u_key] = len(vmap)
        if ln.v_key not in vmap:
            vmap[ln.v_key] = len(vmap)

    v_count = len(vmap)
    nowhere = v_count
    width = v_count + 1

    ui = [vmap[line_objs[g].u_key] for g in remaining]
    vi = [vmap[line_objs[g].v_key] for g in remaining]

    outer_masks, hole_masks = _feasibility_masks(art)

    constraints: list[list[tuple[int, int]]] = [[] for _ in range(m)]
    for j, gi in enumerate(remaining):
        bit_G = 1 << gi
        for om, hm in zip(outer_masks, hole_masks):
            if om & bit_G:
                constraints[j].append((om & ~bit_G, hm))

    total_masks = 1 << m
    prior_full = [0] * total_masks
    for mask in range(1, total_masks):
        lb = mask & -mask
        j0 = lb.bit_length() - 1
        prior_full[mask] = prior_full[mask ^ lb] | (1 << remaining[j0])
    if cut_mask:
        for mask in range(total_masks):
            prior_full[mask] |= cut_mask

    size = total_masks * width
    costs = bytearray([_INF]) * size
    parents = array("i", [-1]) * size
    choices = bytearray([_INF]) * size

    start_tip = vmap[tip_key] if tip_key is not None and tip_key in vmap else nowhere
    costs[start_tip] = 0

    full_mask = total_masks - 1
    _costs, _parents, _choices = costs, parents, choices
    _width, _cons, _ui, _vi = width, constraints, ui, vi

    for mask in range(total_masks):
        base_state = mask * _width
        prior = prior_full[mask]
        remaining_bits = full_mask ^ mask
        for ti in range(_width):
            c = _costs[base_state + ti]
            if c == _INF:
                continue
            rb = remaining_bits
            while rb:
                bit = rb & -rb
                rb -= bit
                j = bit.bit_length() - 1

                feasible = True
                for rest_om, hm in _cons[j]:
                    if (prior & rest_om) == rest_om and (prior & hm) != hm:
                        feasible = False
                        break
                if not feasible:
                    continue

                uj, vj = _ui[j], _vi[j]
                new_base = (mask | bit) * _width

                nc = c if ti == uj else c + 1
                ns = new_base + vj
                if nc < _costs[ns]:
                    _costs[ns] = nc
                    _parents[ns] = base_state + ti
                    _choices[ns] = j << 1

                nc = c if ti == vj else c + 1
                ns = new_base + uj
                if nc < _costs[ns]:
                    _costs[ns] = nc
                    _parents[ns] = base_state + ti
                    _choices[ns] = (j << 1) | 1

    goal_base = full_mask * width
    goal = -1
    best = _INF
    for ti in range(v_count):
        c = costs[goal_base + ti]
        if c < best:
            best = c
            goal = goal_base + ti

    meta = {
        "algorithm": "exact-subset-dp",
        "remaining_edges": m,
        "vertices": v_count,
        "best_cost": int(best) if best != _INF else None,
        "complexity": "O(2^remaining_lines × endpoints)",
    }
    if goal < 0 or best == _INF:
        return None, meta

    rev: list[tuple[int, str, str, Any, Any]] = []
    cur = goal
    while True:
        ch = choices[cur]
        if ch == _INF:
            break
        j = ch // 2
        orient = ch % 2
        gi = remaining[j]
        ln = line_objs[gi]
        if orient == 0:
            rev.append((gi, ln.u_key, ln.v_key, ln.u, ln.v))
        else:
            rev.append((gi, ln.v_key, ln.u_key, ln.v, ln.u))
        cur = parents[cur]
    rev.reverse()

    return rev, meta


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #

def optimize_plan(
    art: Artwork,
    cut_keys: set[str],
    tip_key: str | None,
    *,
    latched_blockers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """计算续切方案。

    ``latched_blockers``：历史上已触发、需人工/重置才解除的受阻事件；
    与当前状态判定的 blocker 取并集，任一非空则停发刀路（优先于一切）。
    """
    n = len(art.lines)
    key_to_idx = {ln.key: i for i, ln in enumerate(art.lines)}

    cut_mask = 0
    for k in cut_keys:
        if k in key_to_idx:
            cut_mask |= 1 << key_to_idx[k]

    statuses = all_piece_statuses(art, cut_keys)
    now_blocked = [s for s in statuses if s["blocked"]]

    status_by_id = {str(s["piece_id"]): s for s in statuses}
    blocked_map: dict[str, dict[str, Any]] = {}
    for b in latched_blockers or []:
        item = dict(b)
        fresh = status_by_id.get(str(b.get("piece_id")))
        if fresh is not None:
            item.update(
                {
                    "state": "blocked_latched" if not fresh["blocked"] else fresh["state"],
                    "holes_cut": fresh["holes_cut"],
                    "holes_total": fresh["holes_total"],
                    "missing_hole_lines": fresh["missing_hole_lines"],
                    "holes_now_complete": fresh["holes_complete"],
                }
            )
        item.setdefault("latched", True)
        blocked_map[str(b.get("piece_key") or b.get("piece_id"))] = item
    for s in now_blocked:
        blocked_map[str(s["piece_id"])] = {
            "piece_id": s["piece_id"],
            "name": s["name"],
            "state": s["state"],
            "missing_hole_lines": s["missing_hole_lines"],
            "reason": "outer_complete_but_holes_unfinished",
            "latched": False,
        }
    blockers = list(blocked_map.values())

    remaining = [i for i in range(n) if not (cut_mask >> i) & 1]

    base: dict[str, Any] = {
        "artwork_id": art.id,
        "artwork_name": art.name,
        "current_tip": art.endpoint_value(tip_key),
        "tip": art.endpoint_value(tip_key),
        "tip_position": art.endpoint_value(tip_key),
        "tip_known": tip_key is not None,
        "cut_line_count": cut_mask.bit_count(),
        "total_line_count": n,
        "remaining_lines": len(remaining),
        "remaining_line_count": len(remaining),
        "remaining_line_ids": [art.lines[i].id for i in remaining],
        "max_exact_remaining": MAX_EXACT_REMAINING,
        "piece_statuses": statuses,
        "blocked_pieces": blockers,
        "blocked_piece": blockers[0] if blockers else None,
        "blocked_piece_id": (blockers[0].get("piece_id") if blockers else None),
        "blocked": bool(blockers),
        "is_blocked": bool(blockers),
        "paused": False,
        "paused_by_constraint": False,
        "constraint_pieces": [],
        "can_continue": not blockers,
        "toolpath_issued": False,
        "steps": [],
        "order": [],
        "directions": {},
        "direction_list": [],
        "extra_starts": None,
        "start_count": None,
        "starts": None,
        "status": "ok",
        "algorithm": None,
        "solver": None,
        "message": "",
    }

    # 1) 物理闭锁最优先：停发刀路
    if blockers:
        names = "、".join(str(b.get("name") or b.get("piece_id")) for b in blockers)
        base.update(
            status="blocked",
            can_continue=False,
            message=(
                f"纸样 {names} 外廓已切完（已脱落）但镂空线尚未切完，"
                "实切记录已保留；该件受阻，停发刀路。请处理/重置后再续切。"
            ),
        )
        return base

    if not remaining:
        base.update(
            status="complete",
            toolpath_issued=True,
            can_continue=True,
            solver="none",
            algorithm="none",
            extra_starts=0,
            start_count=0,
            starts=0,
            min_extra_starts=0,
            min_starts=0,
            additional_starts=0,
            message="全部刀线均已切完，无需续切。",
        )
        return base

    pending = _pending_constraint_pieces(art, cut_keys)

    if pending:
        base["constraint_pieces"] = pending
        if len(remaining) > MAX_EXACT_REMAINING:
            names = "、".join(str(p["name"] or p["piece_id"]) for p in pending)
            base.update(
                status="constraint_exceeds_limit",
                can_continue=False,
                paused=True,
                paused_by_constraint=True,
                toolpath_issued=False,
                solver="paused",
                algorithm="paused-constraint-over-limit",
                message=(
                    f"还有 {len(pending)} 件纸样同时待切外廓线与镂空线（{names}），"
                    f"剩余 {len(remaining)} 条 > {MAX_EXACT_REMAINING} 条，"
                    "无法在精确求解范围内保证“先镂空、后脱外廓”，已暂停发刀路。"
                    "请先切完这些纸样的镂空线（或把剩余线降到 "
                    f"{MAX_EXACT_REMAINING} 条以内）再查询；实切记录均已保留。"
                ),
            )
            return base
        directed, meta = _plan_exact(art, remaining, cut_keys, tip_key)
        if directed is None:
            base.update(
                status="no_feasible_plan",
                can_continue=False,
                paused=True,
                paused_by_constraint=True,
                solver=meta.get("algorithm"),
                algorithm=meta.get("algorithm"),
                message="在“先镂空后脱外廓”的约束下找不到可行续切顺序。",
            )
            return base
    else:
        directed, _expected, meta = _plan_linear(art, remaining, tip_key)

    emitted = _emit(art, directed, tip_key)
    cost = emitted["cost"]

    base.update(
        status="ok",
        toolpath_issued=True,
        can_continue=True,
        paused=False,
        paused_by_constraint=False,
        steps=emitted["steps"],
        sequence=emitted["steps"],
        order=emitted["order"],
        line_order=emitted["order"],
        directions=emitted["directions"],
        direction_list=emitted["direction_list"],
        extra_starts=cost,
        start_count=cost,
        starts=cost,
        min_extra_starts=cost,
        min_starts=cost,
        additional_starts=cost,
        restart_count=cost,
        remaining_lines=len(remaining),
        remaining_line_count=len(remaining),
        remaining_line_ids=[art.lines[i].id for i in remaining],
        algorithm=meta.get("algorithm"),
        solver=meta.get("algorithm"),
        message=(
            f"最优续切方案需额外起刀 {cost} 次，共 {len(remaining)} 条未切刀线"
            + ("，首刀计一次起刀。" if tip_key is None else "。")
        ),
    )
    return base
