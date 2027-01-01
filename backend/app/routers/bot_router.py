from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Setting, User
from ..auth import require_admin
from ..wa_service import send_wa, normalize_phone
from ..bot_service import (
    process_bot_command,
    test_telegram_bot,
    TELEGRAM_BOT_STATE,
    TELEGRAM_COMMANDS,
)

router = APIRouter(prefix="/api/bot", tags=["Bot Telegram & WhatsApp"])


class TelegramTestRequest(BaseModel):
    token: Optional[str] = None


class BotSimulateRequest(BaseModel):
    channel: str = "whatsapp"  # whatsapp | telegram
    text: str = "menu"


def _extract_wa_webhook_fields(body: dict) -> tuple[str, str, bool, bool]:
    """Ekstrak (sender, text, is_from_me, is_group) dari berbagai format webhook WA Gateway (wa.arscomcopy.com, Fonnte, Baileys, WAHA)."""
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}

    def _pick(*keys):
        for src in (body, data, payload):
            if not isinstance(src, dict):
                continue
            for k in keys:
                val = src.get(k)
                if val is not None and str(val).strip() != "":
                    return val
        return ""

    raw_sender = str(
        _pick("sender", "from", "phone", "number", "remoteJid", "chatId", "pengirim", "author")
    ).strip()
    raw_text = str(
        _pick("message", "text", "body", "pesan", "conversation", "caption")
    ).strip()

    from_me_val = _pick("fromMe", "from_me", "isFromMe", "self")
    is_from_me = str(from_me_val).strip().lower() in ("true", "1", "yes")
    is_group = "@g.us" in raw_sender.lower() or str(_pick("isGroup", "is_group")).strip().lower() in ("true", "1", "yes")

    # Jika grup (@g.us), pertahankan JID grup utuh agar bisa dibalas ke grup; jika pribadi, normalisasi nomor
    if is_group and "@g.us" in raw_sender.lower():
        clean_sender = raw_sender.strip()
    else:
        clean_sender = raw_sender.split("@")[0].split(":")[0]
        clean_sender = normalize_phone(clean_sender) if clean_sender else ""
    return clean_sender, raw_text, is_from_me, is_group


@router.get("/whatsapp/webhook")
def whatsapp_webhook_verify():
    return {"ok": True, "service": "SIRKM WhatsApp Bot Webhook"}


@router.post("/whatsapp/webhook")
async def whatsapp_webhook_inbound(request: Request, db: Session = Depends(get_db)):
    setting = db.query(Setting).filter(Setting.id == 1).first()
    if not setting or not bool(setting.wa_bot_enabled):
        return {"ok": True, "replied": False, "reason": "Bot WhatsApp sedang nonaktif."}

    secret = (setting.wa_bot_secret or "").strip()
    if secret:
        incoming_secret = (
            request.headers.get("X-Bot-Secret")
            or request.headers.get("X-Webhook-Secret")
            or request.headers.get("X-API-Key")
            or request.query_params.get("secret")
            or ""
        ).strip()
        if incoming_secret != secret:
            raise HTTPException(status_code=401, detail="Webhook secret tidak valid.")

    body = {}
    try:
        ctype = (request.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
            parsed = await request.json()
            if isinstance(parsed, dict):
                body = parsed
        else:
            form = await request.form()
            body = dict(form)
    except Exception:
        try:
            parsed = await request.json()
            if isinstance(parsed, dict):
                body = parsed
        except Exception:
            body = {}

    sender, text, is_from_me, is_group = _extract_wa_webhook_fields(body)
    if is_from_me:
        return {"ok": True, "replied": False, "reason": "Ignored fromMe"}
    if is_group and not bool(setting.wa_bot_allow_group):
        return {"ok": True, "replied": False, "reason": "Ignored group chat"}
    if not sender or not text:
        return {"ok": True, "replied": False, "reason": "No sender or text"}

    reply = process_bot_command(text, db, channel="whatsapp", sender_id=sender)
    if not reply or not reply.get("text"):
        return {"ok": True, "replied": False, "reason": "Not a bot command"}

    send_res = await send_wa(sender, reply["text"], db)
    return {
        "ok": True,
        "replied": bool(send_res.get("status")),
        "sender": sender,
        "reply": reply["text"],
        "gateway": send_res,
    }


@router.get("/status")
def get_bot_status(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.query(Setting).filter(Setting.id == 1).first()
    website = ((s.website if s else "") or "https://sirkm.arscomcopy.com").strip().rstrip("/")
    secret = ((s.wa_bot_secret if s else "") or "").strip()
    webhook_url = f"{website}/api/bot/whatsapp/webhook"
    if secret:
        webhook_url = f"{webhook_url}?secret={secret}"
    return {
        "telegram": {
            "enabled": bool(s and s.telegram_bot_enabled),
            "has_token": bool(s and (s.telegram_bot_token or "").strip()),
            "running": TELEGRAM_BOT_STATE["running"],
            "connected": TELEGRAM_BOT_STATE["connected"],
            "username": TELEGRAM_BOT_STATE["username"],
            "first_name": TELEGRAM_BOT_STATE["first_name"],
            "last_error": TELEGRAM_BOT_STATE["last_error"],
            "last_poll_at": TELEGRAM_BOT_STATE["last_poll_at"],
            "commands": TELEGRAM_COMMANDS,
        },
        "whatsapp": {
            "enabled": bool(s and s.wa_bot_enabled),
            "wa_gateway_on": bool(s and s.wa_status == "on"),
            "allow_group": bool(s and s.wa_bot_allow_group),
            "webhook_url": webhook_url,
        },
    }


@router.post("/telegram/test")
async def test_telegram_connection(
    req: TelegramTestRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    s = db.query(Setting).filter(Setting.id == 1).first()
    tok = (req.token or "").strip() or ((s.telegram_bot_token or "").strip() if s else "")
    res = await test_telegram_bot(tok)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message") or "Gagal terhubung ke Telegram Bot.")
    return res


@router.post("/simulate")
def simulate_bot_command(
    req: BotSimulateRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    ch = "telegram" if (req.channel or "").lower() == "telegram" else "whatsapp"
    res = process_bot_command(req.text or "menu", db, channel=ch, sender_id=f"admin-{user.id}")
    if not res:
        return {"matched": False, "text": "(Pesan diabaikan karena bukan perintah bot WA. Ketik 'menu' untuk melihat daftar perintah.)"}
    return {
        "matched": True,
        "text": res.get("text") or "",
        "buttons": res.get("inline_keyboard") or [],
    }
