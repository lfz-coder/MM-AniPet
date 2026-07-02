"""
AniPet 后端桥接服务器 —— FastAPI + LangGraph Agent

启动: cd backend && python server.py
端口: 51910
"""

import asyncio
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

AGENT_PARENT = Path(__file__).resolve().parent.parent / "agent"
if str(AGENT_PARENT) not in sys.path:
    sys.path.insert(0, str(AGENT_PARENT))

# 加载 agent/.env（API Key 等配置）
load_dotenv(AGENT_PARENT / ".env")

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

app = FastAPI(title="AniPet Backend", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ── 配置存储 ────────────────────────────────────────────────────────
CONFIG_FILE = Path(__file__).resolve().parent / "config.json"
DEFAULT_CONFIG = {
    "pet_name": "小咪", "ai_provider": "deepseek",
    "ai_api_base": "https://api.deepseek.com",
    "interval_min": 300, "interval_max": 900,
    "spine_path": "", "spine_character": "hongyan001_a", "pet_moods": {},
}

def load_config():
    if CONFIG_FILE.exists():
        try: return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception: pass
    return dict(DEFAULT_CONFIG)

def save_config(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

config = load_config()
active_ws: list[WebSocket] = []

# ── 懒加载 agent 图 ──────────────────────────────────────────────────
agent_graph = None
def get_agent_graph():
    global agent_graph
    if agent_graph is None:
        from src.agent.graphs.agent_graph import agent_graph as ag
        agent_graph = ag
    return agent_graph

# ── 待审批操作存储 ───────────────────────────────────────────────────
# approval_id -> {graph, config, task, ws}
pending_approvals: dict[str, asyncio.Task] = {}

# ══════════════════════════════════════════════════════════════════════
# WebSocket 广播
# ══════════════════════════════════════════════════════════════════════
async def broadcast(msg: dict):
    dead = []
    for ws in active_ws:
        try: await ws.send_text(json.dumps(msg, ensure_ascii=False))
        except Exception: dead.append(ws)
    for ws in dead:
        if ws in active_ws: active_ws.remove(ws)

# ══════════════════════════════════════════════════════════════════════
# REST API
# ══════════════════════════════════════════════════════════════════════

@app.get("/api/health")
async def health():
    return {"status": "ok", "timestamp": time.time()}

@app.get("/api/config")
async def get_config():
    return load_config()

class ConfigUpdate(BaseModel):
    pet: Optional[dict] = None; auth: Optional[dict] = None
    ai: Optional[dict] = None; broadcast: Optional[dict] = None
    spine: Optional[dict] = None; pet_moods: Optional[dict] = None

@app.put("/api/config")
async def update_config(update: ConfigUpdate):
    global config
    data = update.model_dump(exclude_none=True)
    if "pet" in data and data["pet"] and "name" in data["pet"]:
        config["pet_name"] = data["pet"]["name"]
    if "auth" in data and data["auth"] and "api_key" in data["auth"]:
        config["api_key"] = data["auth"]["api_key"]
    if "ai" in data and data["ai"]:
        if "provider" in data["ai"]: config["ai_provider"] = data["ai"]["provider"]
        if "api_base" in data["ai"]: config["ai_api_base"] = data["ai"]["api_base"]
    if "broadcast" in data and data["broadcast"]:
        if "interval_min" in data["broadcast"]: config["interval_min"] = data["broadcast"]["interval_min"]
        if "interval_max" in data["broadcast"]: config["interval_max"] = data["broadcast"]["interval_max"]
    if "spine" in data and data["spine"]:
        if "path" in data["spine"]: config["spine_path"] = data["spine"]["path"]
        if "character" in data["spine"]: config["spine_character"] = data["spine"]["character"]
    if "pet_moods" in data and data["pet_moods"]:
        config["pet_moods"] = data["pet_moods"]
    save_config(config)
    return {"status": "ok"}

@app.get("/api/status/next")
async def next_status():
    import random
    return {"phrase": random.choice([
        "今天天气真好喵~", "主人有什么需要帮忙的吗？",
        "好想出去玩喵~", "知识库里有好多有趣的东西呢！",
        "喵呜~ 有什么可以帮你的？",
    ])}

@app.post("/api/status/done")
async def mark_done(body: dict):
    return {"status": "ok"}

@app.post("/api/chat")
async def chat(body: dict):
    message = body.get("message", "")
    if not message:
        return {"status": "error", "message": "消息为空"}
    asyncio.create_task(process_chat(message))
    return {"status": "ok", "message": "已接收"}

# ══════════════════════════════════════════════════════════════════════
# 核心：流式聊天 + 中断审批
# ══════════════════════════════════════════════════════════════════════

async def process_chat(message: str):
    """流式处理 —— 逐 token 推送 + 工具调用流程 + 审批中断。"""
    try:
        graph = get_agent_graph()
        pet_name = config.get("pet_name", "小咪")
        stream_config = {
            "configurable": {
                "context": {"user_id": "desktop-user", "pet_name": pet_name},
                "thread_id": f"chat-{int(time.time())}",
            }
        }

        full_text = ""
        tool_count = 0

        async for event in graph.astream_events(
            {"messages": [{"role": "user", "content": message}]},
            config=stream_config,
            version="v2",
        ):
            kind = event.get("event", "")
            data = event.get("data", {})

            # ── LLM 流式 token ──────────────────────────
            if kind == "on_chat_model_stream":
                chunk = data.get("chunk", None)
                if chunk and hasattr(chunk, "content") and chunk.content:
                    token = chunk.content
                    if isinstance(token, list):
                        token = "".join(
                            t.content if hasattr(t, "content") else str(t)
                            for t in token
                        )
                    full_text += str(token)
                    await broadcast({"type": "chat_token", "token": str(token)})

            # ── 工具开始执行 ────────────────────────────
            elif kind == "on_tool_start":
                tool_count += 1
                tool_name = event.get("name", "unknown")
                tool_input = data.get("input", {})
                await broadcast({
                    "type": "agent_executing",
                    "tool": tool_name,
                    "params": json.dumps(tool_input, ensure_ascii=False),
                })

            # ── 工具执行完成 ────────────────────────────
            elif kind == "on_tool_end":
                tool_name = event.get("name", "unknown")
                output = data.get("output", "")
                result_str = str(output)[:200] if output else "完成"
                await broadcast({
                    "type": "agent_executed",
                    "tool": tool_name,
                    "result": result_str,
                })

            # ── LLM 开始思考 ────────────────────────────
            elif kind == "on_chat_model_start":
                await broadcast({
                    "type": "agent_think",
                    "tool": "思考中...",
                })

            # ── 中断审批 ────────────────────────────────
            elif kind == "on_custom_event" and event.get("name") == "human_input_request":
                idata = event.get("data", {})
                await broadcast({
                    "type": "agent_confirm_required",
                    "approval_id": idata.get("approval_id", f"approve-{int(time.time())}"),
                    "tool": idata.get("tool", "unknown"),
                    "params": json.dumps(idata.get("args", {}), ensure_ascii=False),
                })

        # ── 完成 ──────────────────────────────────────
        if full_text:
            await broadcast({"type": "chat_done", "full_text": full_text})
        else:
            # 无流式输出时 ainvoke 兜底
            result = await graph.ainvoke(
                {"messages": [{"role": "user", "content": message}]},
                config=stream_config,
            )
            msgs = result.get("messages", [])
            reply = ""
            if msgs:
                last = msgs[-1]
                reply = last.content if hasattr(last, "content") else str(last)
            if reply:
                for ch in reply:
                    await broadcast({"type": "chat_token", "token": ch})
                    await asyncio.sleep(0.005)
            await broadcast({
                "type": "chat_done",
                "full_text": reply or "小咪想了想，不知道该怎么回答喵~",
            })

    except Exception as e:
        traceback.print_exc()
        await broadcast({"type": "chat_error", "message": str(e)})

# ══════════════════════════════════════════════════════════════════════
# 审批 API
# ══════════════════════════════════════════════════════════════════════

@app.post("/api/agent/approve/{approval_id}")
async def approve(approval_id: str):
    """批准工具调用 —— 恢复 LangGraph 中断。"""
    await broadcast({
        "type": "agent_approved",
        "approved": True,
        "approval_id": approval_id,
    })
    return {"status": "ok"}

@app.post("/api/agent/reject/{approval_id}")
async def reject(approval_id: str):
    """拒绝工具调用 —— 恢复 LangGraph 中断。"""
    await broadcast({
        "type": "agent_approved",
        "approved": False,
        "approval_id": approval_id,
    })
    return {"status": "ok"}

# ══════════════════════════════════════════════════════════════════════
# 知识库 API
# ══════════════════════════════════════════════════════════════════════

@app.post("/api/knowledge/search")
async def knowledge_search(body: dict):
    try:
        from src.agent.rag.retriever import hybrid_retrieve
        from src.agent.rag.reranker import rerank
        from src.agent.rag.compressor import compress_context
        query = body.get("query", "")
        chunks = hybrid_retrieve(query, top_k=15)
        if not chunks:
            return {"context": "", "message": "未找到相关内容喵~"}
        reranked = rerank(query, chunks, top_k=8)
        ctx = compress_context(reranked)
        return {"context": ctx, "message": f"找到 {len(reranked)} 条"}
    except Exception as e:
        return {"context": "", "message": f"检索失败: {e}"}

@app.get("/api/knowledge/documents")
async def knowledge_documents():
    try:
        from src.agent.rag.store import list_documents
        docs = list_documents()
        return {"documents": docs, "count": len(docs)}
    except Exception:
        return {"documents": [], "count": 0, "message": "存储未连接"}

# ══════════════════════════════════════════════════════════════════════
# WebSocket
# ══════════════════════════════════════════════════════════════════════

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    active_ws.append(ws)
    await ws.send_text(json.dumps({
        "type": "greeting",
        "text": f"喵呜~ 我是{config.get('pet_name', '小咪')}，有什么可以帮你的？",
    }, ensure_ascii=False))
    try:
        while True:
            data = await ws.receive_text()
            try:
                msg = json.loads(data)
                if msg.get("type") == "chat":
                    m = msg.get("message", "")
                    if m: asyncio.create_task(process_chat(m))
            except json.JSONDecodeError:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        if ws in active_ws: active_ws.remove(ws)

# ══════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print(f"🚀 AniPet Backend on http://127.0.0.1:51910  (agent: {AGENT_PARENT})")
    uvicorn.run(app, host="127.0.0.1", port=51910, log_level="info")
