"""优化器纯逻辑测试。"""

from app.artwork import parse_artwork
from app.planner import optimize_plan


def make_plan(lines, pieces=None, cut=None, tip=None):
    art = parse_artwork({"lines": lines, "pieces": pieces or []}, artwork_id="t")
    return optimize_plan(art, set(cut or []), tip)


def assert_cost_matches_flags(plan):
    starts = 0
    tip = None if plan.get("current_tip") is None else str(plan["current_tip"])
    for s in plan["steps"]:
        need = tip is None or tip != str(s["start"])
        assert s["start_required"] is need
        assert s["continuous"] is not need
        if need:
            starts += 1
        tip = str(s["end"])
    assert starts == plan["extra_starts"] == plan["start_count"]


def test_single_edge_untouched_counts_one_start():
    p = make_plan([{"id": "a", "endpoints": [1, 2]}])
    assert p["status"] == "ok"
    assert p["extra_starts"] == 1
    assert len(p["steps"]) == 1
    assert p["steps"][0]["start_required"] is True
    assert_cost_matches_flags(p)


def test_connected_pair_chains_with_zero_extra_starts():
    p = make_plan(
        [{"id": "a", "endpoints": [1, 2]}, {"id": "b", "endpoints": [2, 3]}],
        tip="1",
    )
    assert p["extra_starts"] == 0
    assert [s["line_id"] for s in p["steps"]] == ["a", "b"]
    assert (p["steps"][0]["start"], p["steps"][0]["end"]) == (1, 2)
    assert (p["steps"][1]["start"], p["steps"][1]["end"]) == (2, 3)
    assert_cost_matches_flags(p)


def test_disjoint_edges_need_two_starts():
    p = make_plan([
        {"id": "a", "endpoints": [1, 2]},
        {"id": "b", "endpoints": [3, 4]},
    ])
    assert p["extra_starts"] == 2
    assert_cost_matches_flags(p)


def test_square_cycle_one_start():
    lines = [
        {"id": 1, "endpoints": [1, 2]},
        {"id": 2, "endpoints": [2, 3]},
        {"id": 3, "endpoints": [3, 4]},
        {"id": 4, "endpoints": [4, 1]},
    ]
    p = make_plan(lines)
    assert p["extra_starts"] == 1
    assert len(p["steps"]) == 4
    assert_cost_matches_flags(p)


def test_two_squares_sharing_edge_one_euler_chain():
    # 7 条外廓 + 中间共边，奇度点恰为 2、3 -> 一条欧拉迹
    lines = [
        {"id": "L1", "endpoints": [1, 2]},
        {"id": "L2", "endpoints": [2, 3]},
        {"id": "L3", "endpoints": [3, 4]},
        {"id": "L4", "endpoints": [4, 1]},
        {"id": "L5", "endpoints": [2, 5]},
        {"id": "L6", "endpoints": [5, 6]},
        {"id": "L7", "endpoints": [6, 3]},
    ]
    p = make_plan(lines)
    assert p["extra_starts"] == 1
    ids = [s["line_id"] for s in p["steps"]]
    assert sorted(ids) == sorted(["L1", "L2", "L3", "L4", "L5", "L6", "L7"])
    assert_cost_matches_flags(p)


def test_hole_must_precede_completion_of_outer():
    lines = [
        {"id": "O1", "endpoints": [1, 2]},
        {"id": "O2", "endpoints": [2, 3]},
        {"id": "O3", "endpoints": [3, 4]},
        {"id": "O4", "endpoints": [4, 1]},
        {"id": "H", "endpoints": [5, 6]},
    ]
    pieces = [{"id": "P", "outer_lines": ["O1", "O2", "O3", "O4"],
               "hole_lines": ["H"]}]
    p = make_plan(lines, pieces)
    ids = [s["line_id"] for s in p["steps"]]
    h = ids.index("H")
    last_outer = max(ids.index(x) for x in ["O1", "O2", "O3", "O4"])
    assert h < last_outer  # 镂空必须在“最后一条外廓”之前
    assert_cost_matches_flags(p)


def test_partial_outer_can_be_cut_early_then_hole_then_last_outer():
    # 已切 O1、O2（外廓尚未合龙），刀尖在 3；剩余 O3(3-4),O4(4-1),H(5-6)
    lines = [
        {"id": "O1", "endpoints": [1, 2]},
        {"id": "O2", "endpoints": [2, 3]},
        {"id": "O3", "endpoints": [3, 4]},
        {"id": "O4", "endpoints": [4, 1]},
        {"id": "H", "endpoints": [5, 6]},
    ]
    pieces = [{"id": "P", "outer_lines": ["O1", "O2", "O3", "O4"],
               "hole_lines": ["H"]}]
    p = make_plan(lines, pieces, cut={"O1", "O2"}, tip="3")
    ids = [s["line_id"] for s in p["steps"]]
    # O3/O4 不能在 H 之前把外廓合龙：因此 H 必须先于 O3、O4 中收尾的那条
    h = ids.index("H")
    assert h < ids.index("O4") if ids.index("O3") < ids.index("O4") else h < ids.index("O3")
    assert not p["blocked"]
    assert_cost_matches_flags(p)


def test_blocked_when_outer_done_but_hole_missing():
    lines = [
        {"id": "O1", "endpoints": [1, 2]},
        {"id": "O2", "endpoints": [2, 3]},
        {"id": "H", "endpoints": [5, 6]},
    ]
    pieces = [{"id": "P", "outer_lines": ["O1", "O2"], "hole_lines": ["H"]}]
    p = make_plan(lines, pieces, cut={"O1", "O2"}, tip="3")
    assert p["blocked"] is True
    assert p["steps"] == []
    assert p["toolpath_issued"] is False
    assert p["blocked_pieces"][0]["piece_id"] == "P"


def test_complete_state_zero_starts():
    p = make_plan([{"id": "a", "endpoints": [1, 2]}], cut={"a"}, tip="2")
    assert p["status"] == "complete"
    assert p["extra_starts"] == 0
    assert p["steps"] == []


def test_tip_at_non_endpoint_forces_start():
    p = make_plan([{"id": "a", "endpoints": [1, 2]}], tip="99")
    assert p["extra_starts"] == 1
    assert p["steps"][0]["start_required"] is True


# --------------------------------------------------------------------------- #
# 大稿：无工序限制时线性求解；有工序限制且 >14 条时暂停
# --------------------------------------------------------------------------- #

def _grid_lines(rows=4, cols=5):
    def vid(r, c):
        return r * (cols + 1) + c + 1
    return [{"id": f"H{r}_{c}", "endpoints": [vid(r, c), vid(r, c + 1)]}
            for r in range(rows + 1) for c in range(cols)] + [
           {"id": f"V{r}_{c}", "endpoints": [vid(r, c), vid(r + 1, c)]}
           for r in range(rows) for c in range(cols + 1)]


def test_200_line_linear_plan_is_o_n_and_optimal():
    # 200 条首尾相连的线：应 0 次起刀，且算法标记为线性
    lines = [{"id": i, "endpoints": [i, i + 1]} for i in range(1, 201)]
    p = make_plan(lines, tip="1")
    assert p["status"] == "ok"
    assert p["extra_starts"] == 0
    assert p["remaining_lines"] == 200
    assert p["algorithm"] == "linear-euler-trails"
    assert_cost_matches_flags(p)


def test_even_cycle_can_start_at_tip_for_free():
    # 闭合四边形：任一端点作刀尖都可 0 起刀
    lines = [
        {"id": 1, "endpoints": [1, 2]},
        {"id": 2, "endpoints": [2, 3]},
        {"id": 3, "endpoints": [3, 4]},
        {"id": 4, "endpoints": [4, 1]},
    ]
    p = make_plan(lines, tip="3")
    assert p["extra_starts"] == 0
    assert p["steps"][0]["start"] == 3
    assert_cost_matches_flags(p)


def test_constraint_over_14_remaining_pauses_toolpath():
    # 20 件网格纸样，每件 1 条镂空；69 条剩余 > 14 且有工序限制 → 暂停
    lines = _grid_lines() + [
        {"id": f"K{r}_{c}", "endpoints": [1000 + r * 5 + c, 2000 + r * 5 + c]}
        for r in range(4) for c in range(5)
    ]
    pieces = [
        {"id": f"P{r}{c}",
         "outer_lines": [f"H{r}_{c}", f"H{r + 1}_{c}", f"V{r}_{c}", f"V{r}_{c + 1}"],
         "hole_lines": [f"K{r}_{c}"]}
        for r in range(4) for c in range(5)
    ]
    p = make_plan(lines, pieces)
    assert p["status"] == "constraint_exceeds_limit"
    assert p["paused"] is True
    assert p["toolpath_issued"] is False
    assert p["steps"] == []
    assert p["extra_starts"] is None
    assert len(p["constraint_pieces"]) == 20
    assert {x["piece_id"] for x in p["constraint_pieces"]} == {
        f"P{r}{c}" for r in range(4) for c in range(5)
    }


def test_constraint_relieved_recovers_linear_plan():
    # 同一大稿：20 条镂空全部切完后，限制消失 → 恢复线性发刀路
    lines = _grid_lines() + [
        {"id": f"K{r}_{c}", "endpoints": [1000 + r * 5 + c, 2000 + r * 5 + c]}
        for r in range(4) for c in range(5)
    ]
    pieces = [
        {"id": f"P{r}{c}",
         "outer_lines": [f"H{r}_{c}", f"H{r + 1}_{c}", f"V{r}_{c}", f"V{r}_{c + 1}"],
         "hole_lines": [f"K{r}_{c}"]}
        for r in range(4) for c in range(5)
    ]
    holes = {f"K{r}_{c}" for r in range(4) for c in range(5)}
    art = parse_artwork({"lines": lines, "pieces": pieces}, artwork_id="t")
    hole_keys = {art.resolve_line_key(h) for h in holes}
    p = optimize_plan(art, hole_keys, "1")
    assert p["status"] == "ok"
    assert p["toolpath_issued"] is True
    assert p["algorithm"] == "linear-euler-trails"
    assert p["remaining_lines"] == 49
    assert p["constraint_pieces"] == []
    ids = [s["line_id"] for s in p["steps"]]
    assert len(ids) == len(set(ids)) == 49
    assert_cost_matches_flags(p)


def test_constraint_at_most_14_still_exact():
    # 剩余 15 条中含 1 件同时待切外廓+镂空 → 超过 14 暂停；
    # 先切掉任意一条无关线降到 14 条 → 恢复精确求解
    outer = [
        {"id": "O1", "endpoints": [1, 2]},
        {"id": "O2", "endpoints": [2, 3]},
        {"id": "O3", "endpoints": [3, 4]},
        {"id": "O4", "endpoints": [4, 1]},
    ]
    hole = [{"id": "H", "endpoints": [5, 6]}]
    extra = [{"id": f"X{i}", "endpoints": [10 + i, 20 + i]} for i in range(10)]
    pieces = [{"id": "P", "outer_lines": ["O1", "O2", "O3", "O4"],
               "hole_lines": ["H"]}]
    art = parse_artwork({"lines": outer + hole + extra, "pieces": pieces},
                        artwork_id="t")
    p15 = optimize_plan(art, set(), None)
    assert p15["remaining_lines"] == 15
    assert p15["status"] == "constraint_exceeds_limit"
    assert p15["steps"] == []

    p14 = optimize_plan(art, {"X0"}, None)
    assert p14["remaining_lines"] == 14
    assert p14["status"] == "ok"
    assert p14["toolpath_issued"] is True
    assert p14["algorithm"] == "exact-subset-dp"
    assert_cost_matches_flags(p14)
    # 镂空仍须先于外廓合龙
    ids = [s["line_id"] for s in p14["steps"]]
    assert ids.index("H") < max(ids.index(x) for x in ["O1", "O2", "O3", "O4"])


def test_constraint_relieved_above_14_recovers_linear(monkeypatch):
    # 16 条剩余、1 件同时待切外廓+镂空：>14 暂停；
    # 切掉该件最后一条镂空（剩余降到 15 条）后限制解除，恢复线性发刀路。
    outer = [
        {"id": "O1", "endpoints": [1, 2]},
        {"id": "O2", "endpoints": [2, 3]},
        {"id": "O3", "endpoints": [3, 1]},
    ]
    hole = [{"id": "H", "endpoints": [5, 6]}]
    extra = [{"id": f"X{i}", "endpoints": [100 + i, 200 + i]} for i in range(12)]
    pieces = [{"id": "P", "outer_lines": ["O1", "O2", "O3"],
               "hole_lines": ["H"]}]
    art = parse_artwork({"lines": outer + hole + extra, "pieces": pieces},
                        artwork_id="t")
    p16 = optimize_plan(art, set(), None)
    assert p16["remaining_lines"] == 16
    assert p16["status"] == "constraint_exceeds_limit"
    assert p16["steps"] == []

    p15 = optimize_plan(art, {"H"}, None)  # 镂空已切，限制解除
    assert p15["remaining_lines"] == 15
    assert p15["status"] == "ok"
    assert p15["toolpath_issued"] is True
    assert p15["constraint_pieces"] == []
    assert p15["algorithm"] == "linear-euler-trails"
    assert p15["extra_starts"] == 13  # 12 条孤立直线 + 三角外廓 1 条欧拉回路
    assert_cost_matches_flags(p15)


def test_tip_override_changes_starts():
    # 指定刀尖计入起刀次数：三角 O1-O2-O3 从端点 2 刀尖出发可 0 起刀
    lines = [
        {"id": "O1", "endpoints": [1, 2]},
        {"id": "O2", "endpoints": [2, 3]},
        {"id": "O3", "endpoints": [3, 1]},
    ]
    art = parse_artwork({"lines": lines, "pieces": []}, artwork_id="t")
    p_none = optimize_plan(art, set(), None)
    p_tip = optimize_plan(art, set(), "2")
    assert p_none["extra_starts"] == 1
    assert p_tip["extra_starts"] == 0
    assert p_tip["steps"][0]["start"] == 2
    assert p_tip["current_tip"] == 2


def test_latched_blocker_has_priority_over_constraint_pause():
    # 闭锁优先：即使剩余 >14 且暂停条件成立，闭锁仍应给出 blocked 状态
    lines = _grid_lines() + [
        {"id": f"K{r}_{c}", "endpoints": [1000 + r * 5 + c, 2000 + r * 5 + c]}
        for r in range(4) for c in range(5)
    ]
    pieces = [
        {"id": f"P{r}{c}",
         "outer_lines": [f"H{r}_{c}", f"H{r + 1}_{c}", f"V{r}_{c}", f"V{r}_{c + 1}"],
         "hole_lines": [f"K{r}_{c}"]}
        for r in range(4) for c in range(5)
    ]
    art = parse_artwork({"lines": lines, "pieces": pieces}, artwork_id="t")
    p = optimize_plan(
        art, set(), None,
        latched_blockers=[{"piece_key": "P00", "piece_id": "P00",
                           "name": "第1行第1列", "missing_hole_lines": ["K0_0"]}],
    )
    assert p["blocked"] is True
    assert p["status"] == "blocked"
    assert p["steps"] == []
    assert p["constraint_pieces"] == []
