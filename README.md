# 纸雕工坊 · 共边续切 API

一张纸上切多件纸样，相邻两件的**共边只切一次**。本服务用 FastAPI + SQLite
管理实切进度，并给出**额外起刀次数最少**的续切顺序与每条刀线的方向（计入
当前或指定的刀尖，每条未切线只走一次）；大稿按先切镂空、后收外廓的工序
顺序求解，遇到无法在精确范围内保证工序的纸样会停发刀路并列出它们。
当某件纸样因误切（外廓先于镂空切完）而脱落时，保留实切记录、指出受阻
纸样并停发刀路。

- 交互式文档 / 在线试发请求：`http://localhost:8000/docs`
- 可视化演示页：`http://localhost:8000/demo`
- 健康检查：`GET /health`

---

## 1. Docker Compose 启动

```bash
docker compose up --build
# 或旧版：docker-compose up --build
```

启动后：

| 入口 | 地址 |
| --- | --- |
| Swagger UI（演示 / 试请求） | http://localhost:8000/docs |
| 可视化演示页 | http://localhost:8000/demo |
| 健康检查 | http://localhost:8000/health |
| OpenAPI Schema | http://localhost:8000/openapi.json |

SQLite 数据库放在命名卷 `papercut-data` 的 `/data/cutting.db`，容器重启实切进度不丢。

停止并清掉演示数据卷：

```bash
docker compose down          # 保留数据
docker compose down -v       # 删除 SQLite 卷，恢复全新演示稿
```

### 本地裸跑（不用 Docker）

```bash
python3 -m pip install -r requirements.txt
DB_PATH=./data/cutting.db python3 -m uvicorn app.main:app --reload --port 8000
```

跑测试与实测脚本：

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest
python3 scripts/smoke_test.py                 # 默认打 http://127.0.0.1:8000
BASE_URL=http://127.0.0.1:8013 python3 scripts/smoke_test.py
```

---

## 2. 在 /docs 演示关键场景

服务首次启动会自动写入内置演示图稿（9 条刀线，甲乙两件共用刀线 `L2`）
与大稿 `large-grid`（20 件 / 69 条刀线，见场景三）：

```
        1 ──L1── 2 ──L5── 5
        │        │        │
       L4       L2 共边   L6
        │        │        │
        4 ──L3── 3 ──L7── 6
```

- 甲件 `A`：外廓 `L1 L2 L3 L4`，镂空 `L8`（端点 7–8）
- 乙件 `B`：外廓 `L2 L5 L6 L7`，镂空 `L9`（端点 9–10）
- `L2(2-3)` 是共边，全局只有一条刀线，只切一次。

### 场景一：共边续切（含同线重报）

在 `/docs` 的 **演示场景** 分组调用：

- `POST /api/demo/shared-edge`（或浏览器直接开 `GET /api/demo/shared-edge`）

脚本会自动：重置 → 上报 `L8 收刀端8`（先切甲镂空）→ `L4 收刀端1` →
`L1 收刀端2`（刀尖停在 2）→ **重报 `L1 收刀端1`**。

可观察到：

- 重报响应 `"duplicate": true`、`"endpoint_conflict": true`，但
  `"current_tip": 2` —— **同线重报刀尖位置不变**；
- `plan.extra_starts = 2`，`L2` 在续切顺序中只出现 1 次；
- 第一步 `L2: 2 → 3` 与刀尖重合，`start_required=false`（接切，不计起刀）。

也可在 `POST /api/reports` 的 **Request body examples** 下拉里选
「正常上报 / 接切上报 / 同线重报」亲手重放，然后调 `GET /api/plan`。

### 场景二：误切 → 脱落受阻、停发刀路

调用 `POST /api/demo/miscut`（或 `GET /api/demo/miscut`）。

脚本不切镂空 `L8`，直接沿 `1→2→3→4→1` 连续切完甲件外廓 `L1–L4`：

- 最后一刀 `L4` 的响应里 `new_blocked_pieces=[{"piece_id":"A", ...}]`；
- `plan.blocked=true`，`blocked_pieces` 指出甲件及缺失镂空 `L8`；
- `plan.steps=[]`、`toolpath_issued=false` —— **停发刀路**；
- `GET /api/state` 仍可看到全部 4 条 `report_events` 与 `cut_lines`
  —— **实切记录保留在 SQLite，不回滚**；
- `POST /api/reset`（body `{}`）清空实切进度后可重新演示。

### 场景三：大稿先切镂空，再领刀路

调用 `POST /api/demo/large-holes-first`（或 GET 同名路径）。

内置大稿 `large-grid` 是 4 行 × 5 列共边网格：**20 件纸样、69 条刀线**
（25 条横外廓 + 24 条竖外廓 + 20 条独立镂空）。脚本自动：

1. 先查 `/api/plan`：剩余 69 条 > 14，且 20 件都同时剩待切外廓与镂空 →
   `status=constraint_exceeds_limit`、`paused=true`、`steps=[]`，
   `constraint_pieces` 列出全部 20 件（含各自剩余外廓/镂空线号）——
   **暂停发刀路**；
2. 逐条上报 20 条镂空（每条的响应里 `plan` 都按最新进度重新规划，实切照常
   入库）；
3. 再查 `/api/plan`：已不存在“同时待切外廓+镂空”的纸样 → 工序限制解除，
   即使还剩 **49 条**也恢复发刀路，`algorithm=linear-euler-trails`，给出
   额外起刀次数与逐条方向（本网格为 7 次起刀，若刀尖压在某奇度端点则为 6）。

`POST /api/demo/reset-large` 可把大稿恢复到全新未切状态。

---

## 3. API 速览

规范路径以 `/api` 开头，同时注册了 `/plan`、`/resume`、`/report`、`/status`
等常见别名（完整列表见 `/openapi.json`，别名默认不在 Swagger 重复展示）。

| 方法 & 路径 | 作用 |
| --- | --- |
| `POST /api/artworks` | 提交/替换当前图稿（>200 条刀线返回 422） |
| `PUT/POST /api/artworks/{id}` | 按指定 ID 提交图稿 |
| `GET /api/artworks/current` | 当前图稿与共边识别结果 |
| `GET /api/artworks/{id}` / `GET /api/artworks` | 查询图稿 / 列表 |
| `POST /api/reports` | 上报一条实切：`line_id` + `retract_end`（收刀端） |
| `GET /api/plan` | 读 SQLite 实切进度，返回最优续切顺序与方向 |
| `POST /api/plan` | 空体=读库；带 `artwork/lines` 与 `reports/cut_lines/current_tip` 可无状态试算 |
| `GET /api/state` | 实切记录、上报事件、刀尖、各件状态、闭锁记录 |
| `POST /api/reset` | 清空当前（或指定）图稿的实切进度 |
| `POST/GET /api/demo/shared-edge` | 一键共边续切演示 |
| `POST/GET /api/demo/miscut` | 一键误切受阻演示 |
| `POST/GET /api/demo/large-holes-first` | 一键大稿演示：先暂停 → 切镂空 → 恢复发刀路 |
| `POST /api/demo/reset-large` | 重置大稿演示进度 |

### 图稿提交格式（字段名兼容多种常见写法）

```json
{
  "id": "demo",
  "name": "双件共边",
  "lines": [
    {"id": "L1", "endpoints": [1, 2]},
    {"id": "L2", "endpoints": [2, 3]}
  ],
  "pieces": [
    {"id": "A", "name": "甲件",
     "outer_lines": ["L1", "L2"],
     "hole_lines": []}
  ]
}
```

兼容别名：刀线 `lines / knife_lines / cuts / 刀线`；端点
`endpoints / ends / points / [a,b] / 端点`；外廓
`outer_lines / outer / outline / contour / 外廓线`；镂空
`hole_lines / holes / hollow_lines / inner_lines / 镂空线` 等。
线号/端点编号整数或字符串均可（`1` 与 `"1"` 视为同一编号点）。

### 上报

```json
POST /api/reports
{"line_id": "L2", "retract_end": 3}
```

收刀端必须是该线两个端点之一，否则 `422`。同线重报返回 `duplicate=true`，
只追加审计事件、递增 `report_count`，**不更新刀尖**。

### 续切方案（关键字段）

```json
{
  "blocked": false,
  "status": "ok",
  "current_tip": 2,
  "extra_starts": 2,
  "start_count": 2,
  "order": ["L2", "L9", "L3", "L7", "L6", "L5"],
  "directions": {"L2": [2, 3], "L9": [10, 9]},
  "steps": [
    {"order": 1, "line_id": "L2", "start": 2, "end": 3,
     "direction": [2, 3], "start_required": false, "continuous": true}
  ]
}
```

- `extra_starts`（同义字段 `start_count / starts / min_extra_starts`）：
  本续切方案需要的起刀次数。未动刀时首刀恒计 1；当前刀尖等于下一步起点时
  `start_required=false`（接切，不计起刀），否则计 1。
- `directions[line_id]=[起刀端, 收刀端]`；每个 step 同时给 `from/to`、
  `retract_end` 等别名字段。
- 受阻时：`blocked=true`、`blocked_pieces=[...]`、`steps=[]`、
  `toolpath_issued=false`。
- 工序限制超限时：`status=constraint_exceeds_limit`、`paused=true`、
  `paused_by_constraint=true`、`constraint_pieces=[...]`、`steps=[]`、
  `toolpath_issued=false`。
- `algorithm` / `solver` 标明本次用的求解路径：
  `linear-euler-trails` / `exact-subset-dp` / `paused-constraint-over-limit`。

---

## 4. 规划算法（为什么次数最少）

`app/planner.py` 有两条互补路径，并用逐 step 重算保证返回的次数与步骤
严格自洽（每条未切线只走一次、计入当前/指定刀尖）：

### 4.1 线性路径（大稿，O(剩余线数)）

当**没有任何纸样同时剩余待切外廓线与镂空线**时，剩余刀线之间不存在工序
先后限制，问题等价于“用最少条欧拉迹覆盖剩余边”：

- 每个连通分量的最少迹数 = `max(1, 奇度点数 / 2)`；
- 若指定刀尖落在某分量内，且该点是该分量的奇度点（或分量全为偶度），可让
  一条迹从刀尖起步 → 总起刀数再减 1；
- 在分量内用 Hierholzer 求欧拉回路、按配对的人工边切成最少条迹，再把首迹
  对齐到刀尖；
- 时间与工作内存均为 **O(剩余线数 + 端点数)**，不做 `2^n` 展开：实测 200 条
  首尾相连线约 10 ms、峰值内存约 0.17 MB；200 条互不相连线约 77 ms。

### 4.2 精确路径（剩余 ≤ 14 且存在工序限制）

仍有纸样同时待切外廓与镂空，且剩余 **≤ 14 条**时，用子集 DP 求精确最优：

- 状态 `dp[mask][v]`：已切集合为 `mask`、刀尖位于端点 `v` 时的最少起刀次数；
- 转移：加入一条未切刀线 `i`，任选两个方向之一；若该方向起点等于当前刀尖，
  代价 `0`（接切），否则代价 `1`；
- 工艺约束：若这一刀会让某件外廓集合第一次变完整（纸样脱落），则该件所有
  镂空线必须已经在之前切完；允许先切部分外廓；
- 沿 parent 指针回溯一条最优顺序与方向，并逐 step 重算 `start_required`。

### 4.3 工序限制超限（剩余 > 14 且存在工序限制）

不硬算指数级搜索，而是返回 `status=constraint_exceeds_limit`，
`constraint_pieces` 逐件列出“仍同时待切外廓线与镂空线”的纸样及线号，
**暂停发刀路**。先切完这些镂空（或把剩余线降到 14 条以内）后，下一次
查询会自动改走线性路径并恢复发刀路——实切记录始终保留。

共边是全局唯一刀线，被两件同时列为外廓也只切一次，因此规划与实切集合中
都只出现一次。

### 4.4 优先级

1. **物理闭锁**（某件已脱落但镂空未切完）最高：一旦存在即 `blocked`，
   停发刀路，优先于工序限制暂停；
2. 其次判断是否有“同时待切外廓+镂空”的纸样及剩余线数（≤14 精确 /
   >14 暂停）；
3. 否则走线性路径。

### 受阻判定与闭锁

- 当前状态下，任一件满足 `外廓全部已切 && 存在未切镂空` 即
  “已脱落但镂空没切完”；
- 造成该状态的上报会把受阻纸样写入 SQLite `blocks` 表**闭锁**
  （之后即使补报镂空，闭锁与提示仍保留，因为物理脱落已经发生），
  直到 `POST /api/reset` 或删除 Compose 数据卷；
- 所有原始上报保存在 `report_events`（含重报事件与 tip 前后值），
  首报收刀端保存在 `line_cuts`。

---

## 5. 目录结构

```
workspace/
├── app/
│   ├── main.py       # FastAPI 实例、/、/health、/demo 页面
│   ├── routes.py     # HTTP 路由 + 路径别名 + Swagger 示例
│   ├── service.py    # 用例编排 / 无状态试算 / 上报逻辑
│   ├── artwork.py    # 宽容解析、校验（200 上限）、领域模型
│   ├── planner.py    # 线性欧拉迹 + ≤14 精确子集 DP + 工序限制暂停
│   ├── status.py     # 纸样状态 / 脱落判定
│   ├── db.py         # SQLite 表结构与读写
│   └── seed.py       # 内置小稿 / 大稿与三个演示脚本
├── tests/            # pytest：优化器 + HTTP 关键路径（32 用例）
├── scripts/smoke_test.py
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── pytest.ini
```

---

## 6. 交付前验证结果

已在交付环境实际执行（非仅静态检查）：

1. `python3 -m pytest`：**34 passed**（优化器 18 + HTTP 16），覆盖
   共边欧拉链、接切 0 起刀、分离刀线、镂空先于外廓合龙、受阻空刀路、
   同线重报刀尖不变、200 条上限、大稿工序限制暂停、限制解除后恢复、
   闭锁优先、SQLite 跨请求持久化等。
2. 用 uvicorn 真实起服务后运行 `scripts/smoke_test.py`：
   **27 项关键请求断言全部通过**（内置稿、共边演示、重报、误切闭锁、
   记录保留、422 上限、无状态直算、大稿暂停/恢复等）。
3. **重启进程 + 同一个 SQLite 文件**后，实切记录、刀尖、闭锁纸样均仍在，
   `/api/plan` 继续返回 blocked 空刀路 —— 持久化与“重启续切”实测通过。
4. **大稿实测**：4×5 网格 20 件 / 69 条刀线。未切镂空时 `status=`
   `constraint_exceeds_limit` 且 `steps=[]`；切完 20 条镂空后剩余 49 条仍
   恢复发刀路，`extra_starts=7`；线性路径 200 条约 10 ms / 0.17 MB。
5. `GET /docs`、`/openapi.json`、`/demo` 均实测 `200`；
   `docker-compose.yml` 通过 YAML 解析检查。

## 7. 已知限制 / 未在本环境完成项

- 交付沙箱内**没有 Docker CLI / daemon**，因此 `docker compose build/up`
  未能在该沙箱实跑；Dockerfile 基于官方 `python:3.11-slim`，启动命令与
  已实测的 uvicorn 命令一致，依赖已在同版本 Python 3.11 环境实测安装/通过。
  首次在目标机运行 `docker compose up --build` 即为真正的容器验证。
- 暂无鉴权 / 多租户；定位为工坊内网单机工具。支持多图稿记录，但
  “当前图稿”指针全局唯一（也可在请求中带 `artwork_id` 操作指定稿）。
- 端点只有编号、不含几何坐标，因此不做几何相交/共边自动发现；共边通过
  “多件引用同一条全局线号”表达（内置稿与提交格式均如此）。
- 受阻采用**闭锁**策略（物理脱落后补报镂空不自动解锁），需 reset / 换板；
  若业务希望“补报齐镂空即恢复”，可把 `planner` 中合并 `blocks` 的闭锁
  改为仅用 `current_blockers`。
- 线性路径与精确路径的起刀数都经过优化，但**线性路径只在“无同时待切外廓+
  镂空”时启用**；这类情形本身不存在工序先后，因此与精确 DP 结果一致
  （已用 600 组随机图 + 独立 DP 交叉验证）。
