# main.py
import os
import uuid
import traceback
from pathlib import Path
from typing import List, Dict, Any, Optional
from contextlib import asynccontextmanager

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from openai import AsyncOpenAI

import db

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ENV_FILE = BASE_DIR / ".env"

load_dotenv(dotenv_path=ENV_FILE, encoding="utf-8")

DEEPSEEK_API_KEY = (os.getenv("DEEPSEEK_API_KEY") or "").strip().strip('"').strip("'")
if not DEEPSEEK_API_KEY:
    raise RuntimeError("缺少环境变量 DEEPSEEK_API_KEY，请检查 .env 文件")
if not DEEPSEEK_API_KEY.isascii():
    raise RuntimeError("DEEPSEEK_API_KEY 含非 ASCII 字符，请检查 .env 是否填了中文占位符")

# trust_env=False：不读取 Windows 注册表/系统代理，避免 ascii 编码错误
http_client = httpx.AsyncClient(
    trust_env=False,
    timeout=httpx.Timeout(60.0, connect=10.0),
)

client = AsyncOpenAI(
    api_key=DEEPSEEK_API_KEY,
    base_url="https://api.deepseek.com",
    http_client=http_client,
)

MODEL = "deepseek-flash"
SYSTEM_PROMPT = {
    "role": "system",
    "content": "你是一个乐于助人、回答简洁准确的中文助手。请使用 Markdown 格式组织回答。",
}
MAX_CONTEXT_MESSAGES = 20

db.init_db()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    try:
        await client.close()
    except Exception:
        pass
    try:
        await http_client.aclose()
    except Exception:
        pass


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- 请求模型 ----------

class ChatRequest(BaseModel):
    conversation_id: str
    messages: List[Dict[str, Any]] = Field(..., min_length=1)


class CreateConversationRequest(BaseModel):
    title: Optional[str] = None


# ---------- 上下文构建 ----------

def _build_context(messages: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    allowed_roles = {"user", "assistant", "system"}
    cleaned = []
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content", "")
        if role not in allowed_roles or not isinstance(content, str) or not content.strip():
            raise HTTPException(status_code=400, detail="非法的消息格式")
        cleaned.append({"role": role, "content": content})
    recent = cleaned[-MAX_CONTEXT_MESSAGES:]
    return [SYSTEM_PROMPT] + recent


# ---------- 对话管理 ----------

@app.get("/api/conversations")
async def list_conversations():
    return {"conversations": db.list_conversations()}


@app.post("/api/conversations")
async def create_conversation(req: CreateConversationRequest):
    conv_id = uuid.uuid4().hex
    title = (req.title or "新对话").strip()[:50] or "新对话"
    return db.create_conversation(conv_id, title)


@app.get("/api/conversations/{conv_id}")
async def get_conversation(conv_id: str):
    conv = db.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    messages = db.get_messages(conv_id)
    return {"conversation": conv, "messages": messages}


@app.delete("/api/conversations/{conv_id}")
async def delete_conversation(conv_id: str):
    if not db.delete_conversation(conv_id):
        raise HTTPException(status_code=404, detail="对话不存在")
    return {"ok": True}


@app.patch("/api/conversations/{conv_id}")
async def rename_conversation(conv_id: str, req: CreateConversationRequest):
    if not db.get_conversation(conv_id):
        raise HTTPException(status_code=404, detail="对话不存在")
    title = (req.title or "新对话").strip()[:50] or "新对话"
    db.rename_conversation(conv_id, title)
    return {"ok": True, "title": title}


# ---------- 对话接口 ----------

@app.post("/api/chat")
async def chat(req: ChatRequest):
    if not db.get_conversation(req.conversation_id):
        raise HTTPException(status_code=404, detail="对话不存在")

    context = _build_context(req.messages)
    conv_id = req.conversation_id

    async def event_generator():
        full_answer = ""

        last = req.messages[-1]
        if last.get("role") == "user" and last.get("content", "").strip():
            db.add_message(conv_id, "user", last["content"])
            if db.count_messages(conv_id) == 1:
                new_title = last["content"].strip()[:20].replace("\n", " ") or "新对话"
                db.rename_conversation(conv_id, new_title)

        try:
            stream = await client.chat.completions.create(
                model=MODEL,
                messages=context,
                stream=True,
                temperature=1.0,
                top_p=1.0,
            )
            async for chunk in stream:
                delta = chunk.choices[0].delta if chunk.choices else None
                content = getattr(delta, "content", None) if delta else None
                if content:
                    full_answer += content
                    yield f"data: {content}\n\n"

            if full_answer:
                db.add_message(conv_id, "assistant", full_answer)

            yield "data: [DONE]\n\n"

        except Exception as exc:
            if full_answer:
                try:
                    db.add_message(conv_id, "assistant", full_answer)
                except Exception:
                    pass
            print(f"[STREAM ERROR] {type(exc).__name__}: {exc}")
            traceback.print_exc()
            yield f"data: [ERROR] {type(exc).__name__}: {exc}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------- 静态文件与首页 ----------

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def index():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html)