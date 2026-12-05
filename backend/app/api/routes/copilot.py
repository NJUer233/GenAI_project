"""求职助手对话：多轮对话，助手可读取 / 操作用户数据并调用外部工具；支持 SSE 流式返回过程。"""

import json
import queue
import threading

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.agent.copilot import chat_turn
from app.api.deps import current_workspace, get_llm_client, get_tool_factory, rate_limited
from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFound
from app.db.models import ChatMessage, Conversation, Workspace
from app.db.session import get_db
from app.llm.client import LLMClient
from app.schemas.api import ConversationCreate, ConversationDetail, ConversationOut, MessageCreate, MessageOut
from app.services import applications as apps

INTERRUPTED_REPLY = "（连接已断开，这次回答没有完成）"


class _ClientGone(Exception):
    """流式请求的客户端已断开。"""


router = APIRouter(prefix="/conversations", tags=["copilot"])


def _get_conv(db: Session, ws: Workspace, conv_id: str) -> Conversation:
    c = db.get(Conversation, conv_id)
    if not c or c.workspace_id != ws.id:
        raise NotFound("对话不存在")
    return c


@router.post("", response_model=ConversationOut, status_code=201, summary="新建对话（可绑定某个投递）")
def create_conversation(body: ConversationCreate, ws: Workspace = Depends(current_workspace),
                        db: Session = Depends(get_db)):
    if body.application_id:
        apps.get_application(db, ws, body.application_id)
    c = Conversation(workspace_id=ws.id, application_id=body.application_id, title=body.title or "新对话")
    db.add(c)
    db.commit()
    return c


@router.get("", response_model=list[ConversationOut], summary="对话列表")
def list_conversations(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return db.query(Conversation).filter(Conversation.workspace_id == ws.id).order_by(Conversation.created_at.desc()).all()


@router.get("/{conv_id}", response_model=ConversationDetail, summary="对话详情与消息（含每轮的工具调用记录）")
def get_conversation(conv_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return _get_conv(db, ws, conv_id)


@router.delete("/{conv_id}", status_code=204)
def delete_conversation(conv_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    db.delete(_get_conv(db, ws, conv_id))
    db.commit()


@router.post("/{conv_id}/messages", response_model=MessageOut, dependencies=[Depends(rate_limited)],
             summary="发送消息。stream=true 时返回 SSE：tool_call / tool_result / thought / message / done")
def send_message(
    conv_id: str,
    body: MessageCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    client: LLMClient = Depends(get_llm_client),
    tool_factory=Depends(get_tool_factory),
):
    conv = _get_conv(db, ws, conv_id)
    if not body.stream:
        return chat_turn(db, client=client, settings=settings, ws=ws, conv=conv, text=body.text,
                         tool_factory=tool_factory, emit=lambda e: None)

    bind, ws_id = db.get_bind(), ws.id
    q: queue.Queue = queue.Queue()
    gone = threading.Event()

    def emit(ev: dict) -> None:
        # Agent 每一步都会发事件；客户端断开后在下一个事件处停下，不再继续调用模型和工具。
        # 最终的 message 事件发出时回答已经写库，不再中断
        if gone.is_set() and ev.get("type") != "message":
            raise _ClientGone
        q.put(ev)

    def worker():
        # 流式模式在独立线程和独立数据库会话里运行，事件通过队列交给响应生成器
        with Session(bind=bind) as s:
            try:
                chat_turn(s, client=client, settings=settings, ws=s.get(Workspace, ws_id),
                          conv=s.get(Conversation, conv_id), text=body.text, tool_factory=tool_factory, emit=emit)
            except _ClientGone:
                # 只丢弃未提交的部分；已执行完的工具操作（如生成的文书）各自提交过，会保留。
                # 补一条助手消息，让对话历史保持 user / assistant 交替
                s.rollback()
                s.add(ChatMessage(conversation_id=conv_id, role="assistant", content=INTERRUPTED_REPLY, trace=[]))
                s.commit()
            except AppError as e:
                q.put({"type": "error", "code": e.code, "message": e.message})
            except Exception as e:  # noqa: BLE001
                q.put({"type": "error", "code": "internal", "message": type(e).__name__})
            finally:
                q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        try:
            while True:
                try:
                    ev = q.get(timeout=15)
                except queue.Empty:
                    yield ": keep-alive\n\n"
                    continue
                if ev is None:
                    yield "event: done\ndata: {}\n\n"
                    return
                yield f"event: {ev.get('type', 'progress')}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            gone.set()  # 正常结束时 worker 已退出，置位无影响；断开时通知 worker 停止

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
