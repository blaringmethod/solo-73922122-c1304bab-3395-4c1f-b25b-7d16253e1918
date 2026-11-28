"""纸雕工坊 · 续切 API

FastAPI 应用入口。路由保持薄，业务逻辑分布在：
- ``artwork``  图稿解析 / 规范化（兼容多种常见字段命名）
- ``planner``  最少额外起刀的续切顺序 DP
- ``status``   纸样状态 / 脱落受阻判定
- ``db``       SQLite 实切进度
- ``seed``     /docs 一键演示场景
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from . import db
from .routes import router as api_router

DB_PATH = os.environ.get("DB_PATH", os.path.join(os.getcwd(), "data", "cutting.db"))

# 导入即初始化，保证未走 lifespan 的 ASGI/TestClient 直调也能用
db.init_db(DB_PATH)
from .seed import ensure_seed  # noqa: E402

ensure_seed()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db(DB_PATH)
    # 首次启动写入演示图稿（已存在则保留实切进度，不覆盖）
    from .seed import ensure_seed

    ensure_seed()
    yield


app = FastAPI(
    title="纸雕工坊 · 共边续切 API",
    version="1.0.0",
    openapi_tags=[
        {"name": "系统", "description": "健康检查与接口导航"},
        {"name": "图稿", "description": "提交/查询图稿：≤200 条刀线，每件含外廓线与镂空线"},
        {"name": "实切进度", "description": "上报线号 + 收刀端，SQLite 持久化，同线重报刀尖不变"},
        {"name": "续切刀路", "description": "最少额外起刀的续切顺序与刀线方向；闭锁或工序限制超限时停发"},
        {"name": "演示场景", "description": "/docs 一键演示共边续切、误切受阻与大稿先镂空后领刀路"},
    ],
    description=(
        "一张纸上切多件纸样，相邻两件的**共边只切一次**。\n\n"
        "## 核心规则\n"
        "1. 图稿最多 **200 条刀线**，每条刀线有两个端点编号；每件纸样列出"
        " **外廓线** 与 **镂空线**。\n"
        "2. 每件必须**先切完镂空线，再让外廓全部切完**；外廓一切完该件即脱落。\n"
        "3. 操作员每切完一条刀线，用 `POST /api/reports` 上报 **线号 + 收刀端**，"
        "SQLite 保存实切进度与刀尖位置。\n"
        "4. 同一条线重报时按幂等处理：记录留痕，但**刀尖位置不变**。\n"
        "5. `GET /api/plan` 给出**全稿额外起刀次数最少**的续切顺序与每条线的方向"
        "（起刀端 → 收刀端），计入当前/指定刀尖，每条未切线只走一次。"
        "刀尖恰好是下一条线起点时可接切，不计起刀；尚未动刀时首刀计一次起刀。\n"
        "6. 若某件外廓已切完（脱落）但镂空未切完，**实切记录全部保留**，"
        "查询会指出受阻纸样并停发刀路（`steps` 为空）——闭锁优先于其他判断。\n\n"
        "## 大稿求解策略\n"
        "- 没有纸样同时留下待切外廓线与镂空线时，用**线性欧拉迹**构造，"
        "时间与工作内存随剩余线数线性增长，200 条刀线毫秒级完成；\n"
        "- 若仍有纸样同时待切外廓与镂空：剩余 **≤ 14 条**照常用子集 DP **精确求解**；"
        "剩余 **> 14 条**则 `status=constraint_exceeds_limit`、列出这些纸样并"
        "**暂停发刀路**（`paused=true`）。\n"
        "- 先切完这些镂空（工序限制解除）后，即使还剩 15 条或更多，也会**自动恢复"
        "发刀路**；上报照常入库，回执中的 `plan` 始终按更新后的进度规划。\n\n"
        "## 在 /docs 快速演示\n"
        "- 共边续切：依次调用 `POST /api/demo/shared-edge`（或 GET 同名路径），"
        "查看返回的最优续切刀路；\n"
        "- 误切受阻：调用 `POST /api/demo/miscut`；\n"
        "- **大稿先切镂空再领刀路**：调用 `POST /api/demo/large-holes-first`"
        "（20 件 / 69 条刀线：先暂停发刀路 → 切完 20 条镂空 → 恢复发刀路）；\n"
        "- 可在 `POST /api/reports` 的 **Request body examples** 中选择"
        "「正常上报 / 同线重报 / 误切最后一刀」亲手重放。\n\n"
        "另有可视化演示页 [`/demo`](/demo)。"
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/health", tags=["系统"], summary="健康检查")
def health():
    return {"status": "ok", "service": "paper-cut-resume-api", "db_path": DB_PATH}


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/api/health", include_in_schema=False)
def api_health():
    return {"status": "ok", "db_path": DB_PATH}


@app.get("/", tags=["系统"], summary="服务入口 / 接口导航")
def root():
    return {
        "service": "paper-cut-resume-api",
        "docs": "/docs",
        "demo_page": "/demo",
        "openapi": "/openapi.json",
        "endpoints": {
            "create_artwork": "POST /api/artworks",
            "current_artwork": "GET /api/artworks/current",
            "report_cut": "POST /api/reports",
            "resume_plan": "GET /api/plan  (也支持 POST /api/plan 直算)",
            "state": "GET /api/state",
            "reset": "POST /api/reset",
            "demo_shared_edge": "POST|GET /api/demo/shared-edge",
            "demo_miscut": "POST|GET /api/demo/miscut",
            "demo_large_holes_first": "POST|GET /api/demo/large-holes-first",
        },
        "aliases": [
            "/artwork", "/artworks", "/report", "/reports", "/cut",
            "/resume", "/plan", "/next", "/sequence", "/status", "/progress",
        ],
    }


_DEMO_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>纸雕工坊 · 共边续切 / 误切演示</title>
<style>
  body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;margin:0;background:#f6f3ee;color:#2b2620}
  header{background:#7c3f2c;color:#fff;padding:20px 28px}
  header h1{margin:0 0 6px;font-size:22px}
  header a{color:#ffd9a8}
  main{max-width:1080px;margin:24px auto;padding:0 16px;display:grid;grid-template-columns:1fr 1fr;gap:18px}
  .card{background:#fff;border:1px solid #e6ddcf;border-radius:12px;padding:18px;box-shadow:0 1px 3px rgba(80,50,20,.08)}
  .card h2{margin-top:0;font-size:18px}
  button{background:#7c3f2c;color:#fff;border:0;border-radius:8px;padding:10px 16px;font-size:15px;cursor:pointer;margin:4px 8px 4px 0}
  button.secondary{background:#a98c6d}
  button:hover{filter:brightness(1.08)}
  pre{background:#2b2620;color:#f3e9d8;padding:14px;border-radius:8px;overflow:auto;max-height:520px;font-size:12.5px;line-height:1.5}
  .pill{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;margin-left:8px}
  .ok{background:#e3f4e3;color:#1d6b1d}.bad{background:#fde4e4;color:#a11b1b}
  table{border-collapse:collapse;width:100%;font-size:13px;margin:8px 0}
  th,td{border:1px solid #e6ddcf;padding:4px 8px;text-align:center}
  th{background:#faf6ee}
  .muted{color:#8a7d6b;font-size:13px}
  .full{grid-column:1 / -1}
</style>
</head>
<body>
<header>
  <h1>纸雕工坊 · 共边续切 / 误切演示</h1>
  <div>接口文档与在线 Try-it-out：<a href="/docs">/docs</a> · 机器可读 Schema：<a href="/openapi.json">/openapi.json</a></div>
</header>
<main>
  <section class="card">
    <h2>① 共边续切 <span class="pill ok">最少额外起刀</span></h2>
    <p class="muted">甲乙两件共用刀线 <b>L2（端点 2–3）</b>，全局只切一次。脚本先正确切完甲件镂空 L8，
    并沿 4→1→2 切了 L4、L1，刀尖停在端点 <b>2</b>。查询续切顺序与方向。</p>
    <button onclick="runDemo('shared-edge', this)">运行共边续切脚本</button>
    <button class="secondary" onclick="callApi('GET','/api/plan',null,'plan-out')">仅重新查询 /api/plan</button>
  </section>
  <section class="card">
    <h2>② 误切：外廓先切完 <span class="pill bad">脱落受阻停发刀路</span></h2>
    <p class="muted">不切甲件镂空 L8，直接沿 1→2→3→4→1 切完甲件外廓 L1–L4。
    末刀 L4 一切完甲件即脱落，系统保留全部实切记录并停发刀路。</p>
    <button onclick="runDemo('miscut', this)">运行误切脚本</button>
    <button class="secondary" onclick="callApi('POST','/api/reset',{},'miscut-out')">重置实切进度</button>
  </section>
  <section class="card full">
    <h2>③ 大稿先切镂空再领刀路 <span class="pill ok">20 件 / 69 条刀线</span></h2>
    <p class="muted">4×5 共边网格，每件一条独立镂空。剩余 69 条 &gt; 14 且每件都同时待切
    外廓与镂空，因此先<b>暂停发刀路</b>并列出 20 件；脚本逐条切完 20 条镂空后，
    工序限制解除，即使还剩 49 条也<b>恢复发刀路</b>，按线性欧拉迹给出最优起刀次数。</p>
    <button onclick="runDemo('large-holes-first', this, 'large')">运行大稿演示</button>
    <button class="secondary" onclick="callApi('GET','/api/plan?artwork_id=large-grid',null,'out')">仅查询大稿 /api/plan</button>
    <button class="secondary" onclick="callApi('POST','/api/demo/reset-large',{},'out')">重置大稿进度</button>
  </section>
  <section class="card full">
    <h2>刀路步骤（最近一次 /api/plan 可视化）</h2>
    <div id="steps"><span class="muted">尚未查询。</span></div>
  </section>
  <section class="card full">
    <h2>原始 JSON 输出</h2>
    <pre id="out">点击上方按钮发起真实 HTTP 请求…</pre>
  </section>
</main>
<script>
function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
async function callApi(method, path, body, outId){
  const opt={method, headers:{'Content-Type':'application/json'}};
  if(body!==null && body!==undefined) opt.body=JSON.stringify(body);
  const r=await fetch(path,opt);
  const j=await r.json();
  document.getElementById(outId||'out').textContent=
    method+' '+path+'  →  HTTP '+r.status+'\\n\\n'+JSON.stringify(j,null,2);
  if(path.includes('plan') || j.plan) renderSteps(j.plan||j);
  return j;
}
async function runDemo(name, btn, kind){
  btn.disabled=true;
  try{
    const r=await fetch('/api/demo/'+name,{method:'POST'});
    const j=await r.json();
    document.getElementById('out').textContent=
      'POST /api/demo/'+name+'  →  HTTP '+r.status+'\\n\\n'+JSON.stringify(j,null,2);
    if(kind==='large'){
      renderLarge(j);
    } else {
      renderSteps(j.plan);
    }
  }finally{btn.disabled=false;}
}
function renderLarge(j){
  const box=document.getElementById('steps');
  const b=j.before_holes||{}, a=j.after_holes||{}, logs=j.operator_log||[];
  let html='<p>大稿：<b>'+esc(j.line_count)+'</b> 条刀线 / <b>'+esc(j.piece_count)+'</b> 件纸样</p>';
  html+='<table><tr><th>阶段</th><th>status</th><th>剩余线数</th><th>工序限制纸样</th><th>是否发刀路</th><th>额外起刀</th><th>算法</th></tr>';
  html+='<tr><td>切镂空前</td><td><b>'+esc(b.status)+'</b></td><td>'+esc(b.remaining_lines)+
    '</td><td>'+esc(b.constraint_piece_count)+' 件</td><td>'+(b.toolpath_issued?'✅ 发':'⛔ 停发')+
    '</td><td>'+esc(b.extra_starts??'—')+'</td><td>'+esc(b.algorithm||'—')+'</td></tr>';
  html+='<tr><td>切完 20 条镂空后</td><td><b>'+esc(a.status)+'</b></td><td>'+esc(a.remaining_lines)+
    '</td><td>0 件</td><td>'+(a.toolpath_issued?'✅ 发':'⛔ 停发')+
    '</td><td><b>'+esc(a.extra_starts)+'</b></td><td>'+esc(a.algorithm||'—')+'</td></tr></table>';
  html+='<p class="muted">上报回执中 plan 状态变化：'
    + logs.map(x=>esc(x.line_id)+'→'+esc(x.plan_status)).join('，') + '</p>';
  box.innerHTML=html;
}
function renderSteps(p){
  const box=document.getElementById('steps');
  if(!p){box.innerHTML='<span class="muted">无 plan 数据。</span>';return;}
  if(p.blocked){
    box.innerHTML='<p class="pill bad">受阻：'+esc((p.blocked_pieces||[]).map(x=>x.name||x.piece_id).join('、'))+
      '；刀路已停发（steps 为空）。</p>';
    return;
  }
  if(p.status==='constraint_exceeds_limit'){
    box.innerHTML='<p class="pill bad">工序限制超上限：'+esc((p.constraint_pieces||[]).length)+
      ' 件纸样同时待切外廓与镂空（剩余 '+esc(p.remaining_lines)+' 条 &gt; 14）；已暂停发刀路。'+
      '先切完这些镂空后可恢复。</p>';
    return;
  }
  if(p.status==='complete'){box.innerHTML='<span class="pill ok">全部刀线已切完。</span>';return;}
  let html='<p>额外起刀次数：<b>'+p.extra_starts+'</b>　当前刀尖：<b>'+esc(p.current_tip??'（未动刀）')+
    '</b>　算法：'+esc(p.algorithm||'')+'　剩余：'+esc(p.remaining_lines)+' 条</p>';
  html+='<table><tr><th>顺序</th><th>线号</th><th>起刀端</th><th>收刀端</th><th>方向</th><th>本步是否需要起刀</th></tr>';
  (p.steps||[]).forEach(s=>{
    html+='<tr><td>'+s.order+'</td><td><b>'+esc(s.line_id)+'</b></td><td>'+esc(s.start)+
      '</td><td>'+esc(s.end)+'</td><td>'+esc(s.start)+' → '+esc(s.end)+'</td><td>'+
      (s.start_required?'🔺 起刀 1 次':'✅ 接切')+'</td></tr>';
  });
  html+='</table>';
  box.innerHTML=html;
}
</script>
</body>
</html>
"""


@app.get("/demo", tags=["演示场景"], summary="可视化演示页（共边续切 / 误切）", response_class=HTMLResponse)
def demo_page():
    return HTMLResponse(_DEMO_HTML)
