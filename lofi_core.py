#!/usr/bin/env python3
# ────────────────────────────────────────────────
#   LOFI VOID CORE · clean userbot (hosted mode)
#   Ek process = ek account. Hoster isko env vars se start karta hai.
# ────────────────────────────────────────────────
import asyncio
import ast
from collections import deque
import fcntl
import glob
import html
import json
import operator
import os
import random
import re
import shutil
import sys
import time
import urllib.parse
import uuid
from typing import Dict, Optional, Set, Tuple

import requests
from telethon import TelegramClient, events, functions, types
from telethon.errors import FloodWaitError, MessageNotModifiedError, RPCError
from telethon.sessions import StringSession

# ───────────── config (hoster se aata hai) ─────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
API_ID = int(os.environ["LOFI_API_ID"])
API_HASH = os.environ["LOFI_API_HASH"]
SESSION_STRING = os.environ["LOFI_SESSION"]
OWNER_ID = int(os.environ["LOFI_OWNER_ID"])
PREFIX = os.environ.get("LOFI_PREFIX", "~")[:1] or "~"
DATA_DIR = os.environ.get("LOFI_DATA_DIR", os.path.join(BASE_DIR, "data"))
if not os.path.isabs(DATA_DIR):
    DATA_DIR = os.path.join(BASE_DIR, DATA_DIR)
DATA_DIR = os.path.abspath(DATA_DIR)
ACCOUNT_TAG = os.environ.get("LOFI_TAG", "U000")

os.makedirs(DATA_DIR, exist_ok=True)
TMP_DIR = os.path.join(DATA_DIR, "tmp")
os.makedirs(TMP_DIR, exist_ok=True)

ADMINS_FILE = os.path.join(DATA_DIR, "admins.json")
NOTES_FILE = os.path.join(DATA_DIR, "notes.json")
BANNER_FILE = os.path.join(DATA_DIR, "banner.bin")
BANNER_META = os.path.join(DATA_DIR, "banner.json")
SLIDE_USERS_FILE = os.path.join(DATA_DIR, "slide_users.json")

client = TelegramClient(
    StringSession(SESSION_STRING), API_ID, API_HASH,
    auto_reconnect=True, connection_retries=10, retry_delay=3,
)

START_TIME = time.time()
ME_ID: int = 0
commands: Dict[str, dict] = {}
OWNER_ONLY = {"addadmin", "deladmin", "admins"}


# ───────────── small json storage ─────────────
def _load(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


admins: Set[int] = set(_load(ADMINS_FILE, []))
notes: Dict[str, str] = _load(NOTES_FILE, {})
_slide_users_data = _load(SLIDE_USERS_FILE, [])
slide_users: Set[int] = set()
if isinstance(_slide_users_data, list):
    slide_users = {uid for uid in _slide_users_data if type(uid) is int and uid > 0}
slide_processed_messages: Set[Tuple[int, int]] = set()
slide_processed_order = deque()
auto_react_emoji: Optional[str] = None

SLIDE_TEMPLATES = (
    "@user hey",
    "@user hello",
    "@user hii",
    "@user heyy",
    "@user hello there",
    "@user what's up?",
    "@user hii again",
    "@user how are you?",
    "@user hey there",
    "@user yo!",
    "@user good to see you",
    "@user what's going on?",
    "@user helooo",
    "@user hii bro",
    "@user hey, how's it going?",
)
SLIDE_DEDUP_LIMIT = 2048
_instance_lock = None


# ───────────── look & feel ─────────────
def lofi(body: str, title: str = "LOFI VOID CORE") -> str:
    return (
        f"୨୧ ⋆｡˚  {title}  ˚｡⋆ ୨୧\n"
        "╭─────────────────\n"
        f"{body.strip()}\n"
        "╰─────────────────\n"
        " ☁︎ made for a softer orbit"
    )


def is_owner(uid: Optional[int]) -> bool:
    return bool(uid) and (uid == OWNER_ID or uid == ME_ID)


def is_admin(uid: Optional[int]) -> bool:
    return bool(uid) and (is_owner(uid) or uid in admins)


async def say(event, body: str, title: str = "LOFI VOID CORE"):
    """Apne message ko edit karo, warna reply."""
    text = lofi(body, title)
    try:
        if event.out:
            return await event.edit(text)
        return await event.reply(text)
    except Exception:
        try:
            return await event.reply(text)
        except Exception:
            return None


def register(*names, needs_reply=False, group_only=False):
    def deco(func):
        for n in names:
            commands[n.lower()] = {
                "func": func, "needs_reply": needs_reply, "group_only": group_only,
                "name": names[0],
            }
        return func
    return deco


async def get_target(event, arg: str):
    """Reply se, ya @username / id se user entity nikalo."""
    if event.is_reply:
        r = await event.get_reply_message()
        if r and r.sender_id:
            return await client.get_entity(r.sender_id)
    arg = (arg or "").strip().split()[0] if arg else ""
    if arg:
        try:
            return await client.get_entity(int(arg) if arg.lstrip("-").isdigit() else arg)
        except Exception:
            return None
    return None


def fmt_uptime(sec: float) -> str:
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    return (f"{d}d " if d else "") + f"{h}h {m}m {s}s"


# ═════════════════════ CORE COMMANDS ═════════════════════
@register("menu", "lmenu", "help")
async def cmd_menu(event, _):
    p = PREFIX
    body = (
        f"✦ Core\n"
        f"  {p}ping · {p}status · {p}info · {p}alive\n"
        f"✦ Fun\n"
        f"  {p}flip · {p}dice · {p}fancy · {p}style · {p}emoji\n"
        f"✦ Tools\n"
        f"  {p}calc · {p}weather · {p}ip · {p}short · {p}qrcode · {p}tts · {p}music\n"
        f"✦ Notes\n"
        f"  {p}notesadd · {p}noteslist · {p}notesdelete\n"
        f"✦ Group\n"
        f"  {p}mute · {p}unmute · {p}lock · {p}unlock · {p}throw · {p}purge · {p}add\n"
        f"✦ Auto\n"
        f"  {p}ar <emoji> · {p}sar · {p}send <time> <text>\n"
        f"  {p}txt <name> · {p}stoptxt\n"
        f"✦ Slide System\n"
        f"  {p}slide · {p}stopslide · {p}slidelist\n"
        f"  {p}cslide [TAG] · {p}dcslide [TAG]\n"
        f"✦ Owner\n"
        f"  {p}addadmin · {p}deladmin · {p}admins · {p}banner · {p}rembanner"
    )
    text = lofi(body, f"LOFI MENU · {ACCOUNT_TAG}")
    if os.path.exists(BANNER_FILE):
        meta = _load(BANNER_META, {})
        path = os.path.join(TMP_DIR, "banner" + meta.get("ext", ".jpg"))
        try:
            with open(BANNER_FILE, "rb") as s, open(path, "wb") as d:
                d.write(s.read())
            if event.out:
                await event.delete()
            await client.send_file(event.chat_id, path, caption=text)
            return
        except Exception:
            pass
    if event.out:
        if event.message.message != text:
            try:
                await event.edit(text)
            except MessageNotModifiedError:
                pass
        return
    await event.reply(text)


@register("ping", "lping", "alive")
async def cmd_ping(event, _):
    t0 = time.time()
    await say(event, "⚡ pinging...")
    ms = (time.time() - t0) * 1000
    await say(event, f"🏓 Pong · {ms:.0f} ms\n⏱ Uptime · {fmt_uptime(time.time() - START_TIME)}")


@register("status", "lstatus")
async def cmd_status(event, _):
    me = await client.get_me()
    await say(
        event,
        f"👤 {me.first_name}\n🆔 {me.id}\n👑 Owner · {OWNER_ID}\n"
        f"🏷 Tag · {ACCOUNT_TAG}\n🔑 Prefix · {PREFIX}\n"
        f"⏱ Uptime · {fmt_uptime(time.time() - START_TIME)}",
        "STATUS",
    )


@register("lflip", "flip")
async def cmd_flip(event, _):
    import random
    await say(event, f"🪙 {random.choice(['Heads', 'Tails'])}")


@register("ldice", "dice")
async def cmd_dice(event, _):
    import random
    await say(event, f"🎲 {random.randint(1, 6)}")


# ═════════════════════ ADMIN MGMT ═════════════════════
@register("laddadmin", "addadmin", needs_reply=False)
async def cmd_addadmin(event, arg):
    u = await get_target(event, arg)
    if not u:
        return await say(event, f"❌ Reply karo ya id/@username do\n👉 {PREFIX}addadmin")
    admins.add(u.id)
    _save(ADMINS_FILE, sorted(admins))
    await say(event, f"✅ Admin added → {u.id}")


@register("ldeladmin", "deladmin")
async def cmd_deladmin(event, arg):
    u = await get_target(event, arg)
    if not u:
        return await say(event, f"❌ Reply karo ya id/@username do\n👉 {PREFIX}deladmin")
    admins.discard(u.id)
    _save(ADMINS_FILE, sorted(admins))
    await say(event, f"✅ Admin removed → {u.id}")


@register("ladmins", "admins")
async def cmd_admins(event, _):
    lst = "\n".join(f"  • {a}" for a in sorted(admins)) or "  (koi nahi)"
    await say(event, f"👑 Owner · {OWNER_ID}\n🛡 Admins:\n{lst}")


# ═════════════════════ SLIDE AUTO-REPLY ═════════════════════
async def _slide_target_id(event, arg: str) -> Optional[int]:
    if event.is_reply:
        target = await get_target(event, arg)
        if target and isinstance(target, types.User) and not target.bot:
            return target.id
        return None

    token = (arg or "").strip().split()[0] if arg else ""
    if not token and event.is_private:
        target = await event.get_chat()
        if isinstance(target, types.User) and not target.bot and target.id != ME_ID:
            return target.id
    if token.lstrip("-").isdigit():
        uid = int(token)
        return uid if uid > 0 else None

    target = await get_target(event, token)
    if target and isinstance(target, types.User) and not target.bot:
        return target.id
    return None


@register("slide")
async def cmd_slide(event, arg):
    uid = await _slide_target_id(event, arg)
    if uid is None:
        return await say(
            event,
            f"❌ User nahi mila\n👉 Private chat me {PREFIX}slide bhejo, "
            f"ya reply karo / {PREFIX}slide @username / id",
        )
    slide_users.add(uid)
    _save(SLIDE_USERS_FILE, sorted(slide_users))
    await say(event, f"✅ Slide auto-reply ON globally → {uid}")


@register("stopslide")
async def cmd_stopslide(event, arg):
    uid = await _slide_target_id(event, arg)
    if uid is None:
        return await say(
            event,
            f"❌ User nahi mila\n👉 Private chat me {PREFIX}stopslide bhejo, "
            f"ya reply karo / {PREFIX}stopslide @username / id",
        )
    if uid not in slide_users:
        return await say(event, f"SLIDE STOPPED\nUser ID: {uid}\nStatus: Automatic replies were not active.")
    slide_users.remove(uid)
    _save(SLIDE_USERS_FILE, sorted(slide_users))
    await say(event, f"SLIDE STOPPED\nUser: {uid}\nStatus: Automatic replies disabled across all chats.")


@register("slidelist")
async def cmd_slidelist(event, _):
    rows = []
    for index, uid in enumerate(sorted(slide_users), 1):
        display = "—"
        try:
            user = await client.get_entity(uid)
            username = getattr(user, "username", None)
            first_name = getattr(user, "first_name", None)
            display = f"@{username}" if username else (first_name or "—")
        except Exception as e:
            print(f"[slidelist:{uid}] {type(e).__name__}: {e}", flush=True)
        rows.append(f"{index}. {display}\n   ID: {uid}")
    body = "\n\n".join(rows) or "No active Slide users."
    await say(event, f"SLIDE AUTO-REPLY LIST\n\n{body}\n\nTotal Active: {len(slide_users)}")


# ═════════════════════ CSLIDE (persistent target) ═════════════════════
CSLIDE_FILE = os.path.join(DATA_DIR, "cslide.json")
CSLIDE_DEDUP_LIMIT = 2048
_cslide_processed: Set[Tuple[int, int]] = set()
_cslide_processed_order: deque = deque()
_cslide_busy: Set[Tuple[int, int]] = set()
_cslide_tasks: Dict[Tuple[int, int], asyncio.Task] = {}


def _cslide_load() -> str:
    state = _cslide_state()
    target_id = state.get("target_user_id")
    return str(target_id) if state.get("active") and type(target_id) is int else ""


def _cslide_state() -> dict:
    data = _load(CSLIDE_FILE, {})
    return data if isinstance(data, dict) else {}


def _cslide_save(target_id: int) -> None:
    _save(CSLIDE_FILE, {"active": True, "target_user_id": target_id})


async def _cancel_cslide_operations() -> None:
    current = asyncio.current_task()
    pending = [task for task in _cslide_tasks.values() if task is not current and not task.done()]
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    _cslide_tasks.clear()
    _cslide_processed.clear()
    _cslide_processed_order.clear()
    _cslide_busy.clear()


def _bot_selected(event, arg: str) -> Tuple[bool, str]:
    """(is this account the explicitly selected one, remaining args)."""
    m = re.match(r"^\s*([Uu]\d{3,})(?:\s+(.*))?$", arg or "", re.S)
    if m:
        return m.group(1).upper() == ACCOUNT_TAG.upper(), (m.group(2) or "").strip()
    return bool(event.out), (arg or "").strip()


@register("cslide")
async def cmd_cslide(event, arg):
    selected, rest = _bot_selected(event, arg)
    if not selected:
        return  # another bot was selected -> stay silent, never double-send
    if rest:
        return await say(event, f"❌ Usage → reply karke {PREFIX}cslide")
    if not event.is_reply:
        return await say(event, f"❌ Kisi message par reply karke {PREFIX}cslide bhejo")
    target = await event.get_reply_message()
    if not target:
        return await say(event, "❌ Reply wala message nahi mila")
    target_sender = await target.get_sender()
    if not isinstance(target_sender, types.User) or target_sender.bot or target_sender.id == ME_ID:
        return await say(event, "❌ Reply kisi non-bot Telegram user ke message par karo")
    target_user_id = target_sender.id
    await _cancel_cslide_operations()
    try:
        os.remove(CSLIDE_FILE)
    except FileNotFoundError:
        pass
    if event.out:  # keep the chat clean: only the one reply remains
        try:
            await event.delete()
        except Exception:
            pass
    for template in SLIDE_TEMPLATES:
        response = _format_slide_template(target_user_id, target_sender, template)
        await _send_slide_reply(target, response, target_user_id)
    await say(
        event,
        f"✅ cslide sent all {len(SLIDE_TEMPLATES)} slide texts to target "
        f"<code>{target_user_id}</code> and stopped",
    )


@register("dcslide")
async def cmd_dcslide(event, arg):
    selected, _rest = _bot_selected(event, arg)
    if not selected:
        return
    try:
        os.remove(CSLIDE_FILE)
    except FileNotFoundError:
        pass
    await _cancel_cslide_operations()
    await say(event, "✅ cslide disabled; target removed and saved response kept")


# ═════════════════════ GROUP TOOLS ═════════════════════
async def _need_admin(event) -> bool:
    try:
        perms = await client.get_permissions(event.chat_id, "me")
        if getattr(perms, "is_admin", False):
            return True
    except Exception:
        pass
    await say(event, "❌ Is group me mere paas admin rights nahi hain")
    return False


@register("lmute", "mute", needs_reply=True, group_only=True)
async def cmd_mute(event, arg):
    if not await _need_admin(event):
        return
    u = await get_target(event, arg)
    if not u:
        return await say(event, "❌ Target nahi mila")
    try:
        await client.edit_permissions(event.chat_id, u, send_messages=False)
        await say(event, f"🔇 Muted → {u.id}")
    except Exception as e:
        await say(event, f"❌ Mute fail → {str(e)[:60]}")


@register("lunmute", "unmute", needs_reply=True, group_only=True)
async def cmd_unmute(event, arg):
    if not await _need_admin(event):
        return
    u = await get_target(event, arg)
    if not u:
        return await say(event, "❌ Target nahi mila")
    try:
        await client.edit_permissions(event.chat_id, u, send_messages=True)
        await say(event, f"🔊 Unmuted → {u.id}")
    except Exception as e:
        await say(event, f"❌ Unmute fail → {str(e)[:60]}")


@register("lthrow", "throw", needs_reply=True, group_only=True)
async def cmd_throw(event, arg):
    if not await _need_admin(event):
        return
    u = await get_target(event, arg)
    if not u:
        return await say(event, "❌ Target nahi mila")
    try:
        await client.kick_participant(event.chat_id, u)
        await say(event, f"👢 Removed → {u.id}")
    except Exception as e:
        await say(event, f"❌ Fail → {str(e)[:60]}")


@register("llock", "lock", group_only=True)
async def cmd_lock(event, _):
    if not await _need_admin(event):
        return
    try:
        await client.edit_permissions(event.chat_id, send_messages=False)
        await say(event, "🔒 Group locked")
    except Exception as e:
        await say(event, f"❌ Lock fail → {str(e)[:60]}")


@register("lunlock", "unlock", group_only=True)
async def cmd_unlock(event, _):
    if not await _need_admin(event):
        return
    try:
        await client.edit_permissions(event.chat_id, send_messages=True)
        await say(event, "🔓 Group unlocked")
    except Exception as e:
        await say(event, f"❌ Unlock fail → {str(e)[:60]}")


@register("lpurge", "purge", needs_reply=True)
async def cmd_purge(event, _):
    r = await event.get_reply_message()
    if not r:
        return await say(event, f"❌ Jis message se purge karna hai uspe reply karo")
    ids = []
    try:
        async for m in client.iter_messages(event.chat_id, min_id=r.id - 1, limit=500):
            ids.append(m.id)
        await client.delete_messages(event.chat_id, ids)
    except Exception as e:
        return await say(event, f"❌ Purge fail → {str(e)[:60]}")
    note = await client.send_message(event.chat_id, lofi(f"🧹 Purged {len(ids)} messages"))
    await asyncio.sleep(3)
    try:
        await note.delete()
    except Exception:
        pass


@register("ladd", "add", group_only=True)
async def cmd_add(event, arg):
    names = [u.strip() for u in (arg or "").split(",") if u.strip()][:20]
    if not names:
        return await say(event, f"❌ Usage → {PREFIX}add @user1, @user2")
    added, failed = [], []
    for n in names:
        try:
            ent = await client.get_entity(n)
            await client(functions.channels.InviteToChannelRequest(event.chat_id, [ent]))
            added.append(n)
        except FloodWaitError as fw:
            failed.append(f"{n} (wait {fw.seconds}s)")
            break
        except Exception:
            failed.append(n)
        await asyncio.sleep(2)
    await say(event, f"✅ Added · {', '.join(added) or '—'}\n⚠️ Failed · {', '.join(failed) or '—'}")


# ═════════════════════ AUTO / SCHEDULE ═════════════════════
@register("lar", "ar")
async def cmd_ar(event, arg):
    global auto_react_emoji
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}ar 🔥")
    auto_react_emoji = arg.strip()[:4]
    await say(event, f"✅ Auto react ON → {auto_react_emoji}")


@register("lsar", "sar")
async def cmd_sar(event, _):
    global auto_react_emoji
    auto_react_emoji = None
    await say(event, "✅ Auto react OFF")


def _parse_delay(tok: str) -> Optional[float]:
    m = re.fullmatch(r"(\d+)([smhd]?)", tok.lower())
    if not m:
        return None
    n, u = int(m.group(1)), m.group(2) or "s"
    return n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[u]


@register("send", "lsend")
async def cmd_send(event, arg):
    parts = (arg or "").split(maxsplit=1)
    delay = _parse_delay(parts[0]) if parts else None
    if delay is None or len(parts) < 2:
        return await say(event, f"❌ Usage → {PREFIX}send 10m hello")
    chat, text = event.chat_id, parts[1]
    await say(event, f"⏳ Scheduled · {parts[0]}")

    async def later():
        await asyncio.sleep(delay)
        try:
            await client.send_message(chat, text)
        except Exception:
            pass
    asyncio.create_task(later())


# ═════════════════════ TXT TEMPLATE ═════════════════════
NC_EMOJI = [
    "🌑", "🌒", "🌓", "🌔", "🌕", "🌙", "🌖", "🌗", "🌘", "🌚",
    "☀️", "☁️", "⛅", "⛈️", "🌤️", "🌥️", "🌦️", "🌧️", "🌨️", "🌩️",
    "⭐", "❄️", "🌀", "🌪️", "⚡", "☔", "💧",
]

LONG_MASS_TEMPLATE = """ㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤㅤ/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/n#/𓆩{emoji}𓆪 𓆩{text}𓆪 script gowd lofi h bas . 𓆩{emoji}𓆪 /n#"""

NC_EMOJI_STYLE = "{emoji}˚#{text} lofipapapq h papa duniya ka papa ¡!𓆩{emoji}𓆪˚>"

LONG_MASS = (LONG_MASS_TEMPLATE + "\n\n") * 1

STYLE_TEMPLATE = [
    "-🖤-𓍯𓂃⚚ {text} -🖤-𓍯𓂃",
    "-❤️-𓍯𓂃⚚ {text} -❤️-𓍯𓂃",
    "-🩷-𓍯𓂃⚚ {text} -🩷-𓍯𓂃",
    "-🩵-𓍯𓂃⚚ {text} -🩵-𓍯𓂃",
    "-💙-𓍯𓂃⚚ {text} -💙-𓍯𓂃",
    "-💜-𓍯𓂃⚚ {text} -💜-𓍯𓂃",
    "-🤍-𓍯𓂃⚚ {text} -🤍-𓍯𓂃",
    "-🤎-𓍯𓂃⚚ {text} -🤎-𓍯𓂃",
    "-💛-𓍯𓂃⚚ {text} -💛-𓍯𓂃",
    "-💚-𓍯𓂃⚚ {text} -💚-𓍯𓂃",
    "-🧡-𓍯𓂃⚚ {text} -🧡-𓍯𓂃",
    "-💖-𓍯𓂃⚚ {text} -💖-𓍯𓂃",
    "-💘-𓍯𓂃⚚ {text} -💘-𓍯𓂃",
    "-💝-𓍯𓂃⚚ {text} -💝-𓍯𓂃",
    "-💞-𓍯𓂃⚚ {text} -💞-𓍯𓂃",
    "-💕-𓍯𓂃⚚ {text} -💕-𓍯𓂃",
    "-💓-𓍯𓂃⚚ {text} -💓-𓍯𓂃",
    "-💗-𓍯𓂃⚚ {text} -💗-𓍯𓂃",
    "-💟-𓍯𓂃⚚ {text} -💟-𓍯𓂃",
    "-❣️-𓍯𓂃⚚ {text} -❣️-𓍯𓂃",
    "-🔥-𓍯𓂃⚚ {text} -🔥-𓍯𓂃",
    "-⚡-𓍯𓂃⚚ {text} -⚡-𓍯𓂃",
    "-✨-𓍯𓂃⚚ {text} -✨-𓍯𓂃",
    "-⭐-𓍯𓂃⚚ {text} -⭐-𓍯𓂃",
    "-🌟-𓍯𓂃⚚ {text} -🌟-𓍯𓂃",
    "-🌙-𓍯𓂃⚚ {text} -🌙-𓍯𓂃",
    "-🌈-𓍯𓂃⚚ {text} -🌈-𓍯𓂃",
    "-☁️-𓍯𓂃⚚ {text} -☁️-𓍯𓂃",
    "-🌊-𓍯𓂃⚚ {text} -🌊-𓍯𓂃",
    "-🌸-𓍯𓂃⚚ {text} -🌸-𓍯𓂃",
    "-🌹-𓍯𓂃⚚ {text} -🌹-𓍯𓂃",
    "-🦋-𓍯𓂃⚚ {text} -🦋-𓍯𓂃",
    "-👑-𓍯𓂃⚚ {text} -👑-𓍯𓂃",
    "-⚔️-𓍯𓂃⚚ {text} -⚔️-𓍯𓂃",
    "-🏆-𓍯𓂃⚚ {text} -🏆-𓍯𓂃",
    "-🎯-𓍯𓂃⚚ {text} -🎯-𓍯𓂃",
    "-💎-𓍯𓂃⚚ {text} -💎-𓍯𓂃",
    "-🔱-𓍯𓂃⚚ {text} -🔱-𓍯𓂃",
    "-🪐-𓍯𓂃⚚ {text} -🪐-𓍯𓂃",
    "-🚀-𓍯𓂃⚚ {text} -🚀-𓍯𓂃",
    "-✈️-𓍯𓂃⚚ {text} -✈️-𓍯𓂃",
    "-🚁-𓍯𓂃⚚ {text} -🚁-𓍯𓂃",
    "-𝐍ᴜʟʟx- 𝐊ɪ 𝐆ᴜʟᴀᴍɪ 𝐊ᴀʀ",
    "-🚂-𓍯𓂃⚚ {text} -🚂-𓍯𓂃",
    "-🚗-𓍯𓂃⚚ {text} -🚗-𓍯𓂃",
    "-🏍️-𓍯𓂃⚚ {text} -🏍️-𓍯𓂃",
    "-⚓-𓍯𓂃⚚ {text} -⚓-𓍯𓂃",
    "-🧿-𓍯𓂃⚚ {text} -🧿-𓍯𓂃",
    "-🔮-𓍯𓂃⚚ {text} -🔮-𓍯𓂃",
    "-🎀-𓍯𓂃⚚ {text} -🎀-𓍯𓂃",
    "-🏴-𓍯𓂃⚚ {text} -🏴-𓍯𓂃",
    "-🚩-𓍯𓂃⚚ {text} -🚩-𓍯𓂃",
]

TXT_TEMPLATE = LONG_MASS_TEMPLATE
TXT_PLACEHOLDER = "{text}"
TXT_NAME_MAX = 64
TXT_CHUNK_U16 = 4000
TXT_SEND_INTERVAL = 2.0
_txt_jobs: Dict[int, asyncio.Task] = {}


def _txt_template(emoji: Optional[str] = None) -> Optional[str]:
    if emoji is None:
        emoji = random.choice(NC_EMOJI)
    return TXT_TEMPLATE.format(emoji=emoji, text="{text}")


def _u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _split_text(text: str, limit: int = TXT_CHUNK_U16) -> list:
    """Split at line breaks into pieces <= limit; one piece when it already fits."""
    if _u16(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for line in text.split("\n"):
        while _u16(line) > limit:  # a single huge line: cut by characters
            cut = len(line)
            while _u16(line[:cut]) > limit:
                cut -= 50
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:cut])
            line = line[cut:]
        cand = line if not cur else cur + "\n" + line
        if _u16(cand) > limit:
            chunks.append(cur)
            cur = line
        else:
            cur = cand
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c.strip()]


@register("txt")
async def cmd_txt(event, arg):
    name = (arg or "").strip()
    if not name:
        return await say(event, f"❌ Name do\n👉 {PREFIX}txt <name>")
    if len(name) > TXT_NAME_MAX or re.search(r"[\x00-\x1f\x7f]", name):
        return await say(event, f"❌ Name 1 line ka ho aur max {TXT_NAME_MAX} characters")
    emoji_index = random.randrange(len(NC_EMOJI))
    template = _txt_template(NC_EMOJI[emoji_index])
    if template is None:
        return await say(event, "❌ Embedded TXT template nahi mila")
    if TXT_PLACEHOLDER not in template:
        return await say(event, f"❌ Template me {TXT_PLACEHOLDER} placeholder nahi hai")
    chat = event.chat_id
    running = _txt_jobs.get(chat)
    if running and not running.done():
        return await say(event, f"⏳ Is chat me txt abhi chal raha hai — {PREFIX}stoptxt se roko")
    sent = 0

    async def run():
        nonlocal sent, emoji_index
        try:
            while True:
                template = _txt_template(NC_EMOJI[emoji_index])
                emoji_index = (emoji_index + 1) % len(NC_EMOJI)
                chunks = _split_text(template.replace(TXT_PLACEHOLDER, name))
                for part in chunks:
                    while True:
                        try:
                            await client.send_message(chat, part, parse_mode=None, link_preview=False)
                        except FloodWaitError as e:
                            print(f"[txt] FloodWait {e.seconds}s; retrying", flush=True)
                            await asyncio.sleep(e.seconds)
                            continue
                        break
                    sent += 1
                    await asyncio.sleep(TXT_SEND_INTERVAL)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[txt] send failed: {type(e).__name__}", flush=True)
            await say(event, f"❌ txt bhejna fail hua ({sent} parts bheje gaye)")
        finally:
            if _txt_jobs.get(chat) is asyncio.current_task():
                _txt_jobs.pop(chat, None)

    task = asyncio.create_task(run())
    _txt_jobs[chat] = task
    if event.out:  # sent once; drop the command message
        try:
            await event.delete()
        except Exception:
            pass


@register("stoptxt")
async def cmd_stoptxt(event, _):
    chat = event.chat_id
    task = _txt_jobs.get(chat)
    if not task or task.done():
        return await say(event, "ℹ️ Koi txt pending nahi hai")
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    if _txt_jobs.get(chat) is task:
        _txt_jobs.pop(chat, None)
    await say(event, "⛔ txt cancelled")


# ═════════════════════ NOTES ═════════════════════
@register("lnotesadd", "notesadd")
async def notes_add(event, arg):
    parts = (arg or "").split(maxsplit=1)
    if len(parts) < 2:
        return await say(event, f"❌ Usage → {PREFIX}notesadd <name> <text>")
    notes[parts[0].lower()] = parts[1]
    _save(NOTES_FILE, notes)
    await say(event, f"✅ Note saved → {parts[0]}")


@register("lnoteslist", "noteslist")
async def notes_list(event, arg):
    if arg:
        v = notes.get(arg.strip().lower())
        return await say(event, v if v else "❌ Note nahi mila")
    lst = "\n".join(f"  • {k}" for k in sorted(notes)) or "  (khali)"
    await say(event, f"📝 Notes:\n{lst}")


@register("lnotesdelete", "notesdelete")
async def notes_delete(event, arg):
    k = (arg or "").strip().lower()
    if k in notes:
        notes.pop(k)
        _save(NOTES_FILE, notes)
        return await say(event, f"✅ Deleted → {k}")
    await say(event, "❌ Note nahi mila")


# ═════════════════════ TOOLS ═════════════════════
@register("ltts", "tts")
async def cmd_tts(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}tts <text>")
    try:
        from gtts import gTTS
    except ImportError:
        return await say(event, "❌ gTTS install nahi hai")
    await say(event, "⚡ generating tts...")
    fname = os.path.join(TMP_DIR, f"tts_{int(time.time())}.mp3")
    try:
        await asyncio.to_thread(lambda: gTTS(text=arg[:3000], lang="hi").save(fname))
        if event.out:
            await event.delete()
        await client.send_file(event.chat_id, fname, voice_note=True)
    except Exception as e:
        await say(event, f"❌ TTS fail → {str(e)[:50]}")
    finally:
        try:
            os.remove(fname)
        except Exception:
            pass


@register("lqrcode", "qrcode")
async def cmd_qr(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}qrcode <text>")
    try:
        import qrcode
    except ImportError:
        return await say(event, "❌ qrcode install nahi hai")
    fname = os.path.join(TMP_DIR, f"qr_{int(time.time())}.png")
    try:
        qrcode.make(arg[:1000]).save(fname)
        if event.out:
            await event.delete()
        await client.send_file(event.chat_id, fname, caption=lofi("📱 QR ready"))
    finally:
        try:
            os.remove(fname)
        except Exception:
            pass


@register("lfancy", "fancy")
async def cmd_fancy(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}fancy <text>")
    t = arg[:500]
    styles = [
        t.upper(), t.lower(), f"★彡 {t} 彡★", f"『 {t} 』", f"✦ {t} ✦", f"☾ {t} ☽",
        f"➳ {t} ➳", f"❖ {t} ❖", f"♛ {t} ♛", f"✧･ﾟ: *✧ {t} ✧*:･ﾟ✧", f"꧁ {t} ꧂",
        f"░▒▓ {t} ▓▒░", f"✿ {t} ✿", f"⟪ {t} ⟫", f"⌁ {t} ⌁",
    ]
    await say(event, "\n".join(styles), "FANCY")


_UP = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LO = "abcdefghijklmnopqrstuvwxyz"
_FONTS = {
    "bold": ("𝐀𝐁𝐂𝐃𝐄𝐅𝐆𝐇𝐈𝐉𝐊𝐋𝐌𝐍𝐎𝐏𝐐𝐑𝐒𝐓𝐔𝐕𝐖𝐗𝐘𝐙", "𝐚𝐛𝐜𝐝𝐞𝐟𝐠𝐡𝐢𝐣𝐤𝐥𝐦𝐧𝐨𝐩𝐪𝐫𝐬𝐭𝐮𝐯𝐰𝐱𝐲𝐳"),
    "italic": ("𝘈𝘉𝘊𝘋𝘌𝘍𝘎𝘏𝘐𝘑𝘒𝘓𝘔𝘕𝘖𝘗𝘘𝘙𝘚𝘛𝘜𝘝𝘞𝘟𝘠𝘡", "𝘢𝘣𝘤𝘥𝘦𝘧𝘨𝘩𝘪𝘫𝘬𝘭𝘮𝘯𝘰𝘱𝘲𝘳𝘴𝘵𝘶𝘷𝘸𝘹𝘺𝘻"),
    "mono": ("𝙰𝙱𝙲𝙳𝙴𝙵𝙶𝙷𝙸𝙹𝙺𝙻𝙼𝙽𝙾𝙿𝚀𝚁𝚂𝚃𝚄𝚅𝚆𝚇𝚈𝚉", "𝚊𝚋𝚌𝚍𝚎𝚏𝚐𝚑𝚒𝚓𝚔𝚕𝚖𝚗𝚘𝚙𝚚𝚛𝚜𝚝𝚞𝚟𝚠𝚡𝚢𝚣"),
    "smallcaps": (_UP, "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ"),
    "circle": ("ⒶⒷⒸⒹⒺⒻⒼⒽⒾⒿⓀⓁⓂⓃⓄⓅⓆⓇⓈⓉⓊⓋⓌⓍⓎⓏ", "ⓐⓑⓒⓓⓔⓕⓖⓗⓘⓙⓚⓛⓜⓝⓞⓟⓠⓡⓢⓣⓤⓥⓦⓧⓨⓩ"),
}


def _conv(text, up, lo):
    out = []
    ul, ll = list(up), list(lo)
    for ch in text:
        if ch in _UP:
            out.append(ul[_UP.index(ch)])
        elif ch in _LO:
            out.append(ll[_LO.index(ch)])
        else:
            out.append(ch)
    return "".join(out)


@register("lstyle", "style")
async def cmd_style(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}style <text>")
    lines = [f"{name}: {_conv(arg[:300], *f)}" for name, f in _FONTS.items()]
    await say(event, "\n".join(lines), "STYLE")


@register("lemoji", "emoji")
async def cmd_emoji(event, arg):
    import random
    pool = "🌙✨☁️🌸🦋🫧💫🪐🌷🍃🎧🤍🩵💜🔮🌊"
    n = max(1, min(int(arg), 40)) if (arg or "").isdigit() else 12
    await say(event, " ".join(random.choice(pool) for _ in range(n)))


_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _safe_eval(node):
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _safe_eval(node.left), _safe_eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 100:
            raise ValueError("power too big")
        return _OPS[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("bad expression")


@register("lcalc", "calc")
async def cmd_calc(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}calc 2+2*5")
    try:
        res = _safe_eval(ast.parse(arg.strip(), mode="eval"))
        await say(event, f"🧮 {arg.strip()} = {res}")
    except Exception:
        await say(event, "❌ Invalid expression")


def _get(url, **kw):
    return requests.get(url, timeout=10, **kw)


@register("lweather", "weather")
async def cmd_weather(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}weather <city>")
    try:
        r = await asyncio.to_thread(_get, f"https://wttr.in/{requests.utils.quote(arg)}?format=j1")
        d = r.json()
        c = d["current_condition"][0]
        await say(
            event,
            f"📍 {arg}\n🌡 {c['temp_C']}°C (feels {c['FeelsLikeC']}°C)\n"
            f"☁️ {c['weatherDesc'][0]['value']}\n💧 {c['humidity']}% · 💨 {c['windspeedKmph']} km/h",
            "WEATHER",
        )
    except Exception:
        await say(event, "❌ Weather fetch fail")


@register("lip", "ip")
async def cmd_ip(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}ip <ip/domain>")
    try:
        r = await asyncio.to_thread(_get, f"http://ip-api.com/json/{requests.utils.quote(arg.strip())}")
        d = r.json()
        if d.get("status") != "success":
            return await say(event, "❌ Lookup fail")
        await say(
            event,
            f"🌐 {d['query']}\n📍 {d['city']}, {d['regionName']}, {d['country']}\n🏢 {d['isp']}",
            "IP INFO",
        )
    except Exception:
        await say(event, "❌ Lookup fail")


@register("lshort", "short")
async def cmd_short(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}short <url>")
    try:
        r = await asyncio.to_thread(_get, f"https://tinyurl.com/api-create.php?url={requests.utils.quote(arg.strip())}")
        await say(event, f"🔗 {r.text.strip()}")
    except Exception:
        await say(event, "❌ Short fail")


@register("linfo", "info")
async def cmd_info(event, arg):
    u = await get_target(event, arg) or await client.get_me()
    name = " ".join(x for x in [getattr(u, "first_name", ""), getattr(u, "last_name", "")] if x)
    await say(
        event,
        f"👤 {name or '—'}\n🆔 {u.id}\n🔗 @{getattr(u, 'username', None) or '—'}\n"
        f"🤖 Bot · {'yes' if getattr(u, 'bot', False) else 'no'}",
        "USER INFO",
    )


# ═════════════════════ MUSIC ═════════════════════
# Sources (official / licensed access only — no cookies, no browser profile, no .exe):
#   1. Jamendo  — Creative-Commons full tracks (needs a free JAMENDO_CLIENT_ID)
#   2. Deezer   — official public search API: 30s previews + artwork
#   3. iTunes   — official Search API: 30s previews + artwork
#   opt-in: YouTube through the yt-dlp python module, only when MUSIC_ALLOW_YOUTUBE=1.
#           It never uses cookies; a sign-in/bot challenge is reported, not bypassed.
def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.environ.get(name, default))))
    except (TypeError, ValueError):
        return default


MUSIC_MAX_MB = _env_int("MUSIC_MAX_MB", 50, 1, 2000)
MUSIC_MAX_BYTES = MUSIC_MAX_MB * 1024 * 1024
MUSIC_DL_TIMEOUT = 120                      # seconds, whole audio download
MUSIC_IMG_MAX_BYTES = 5 * 1024 * 1024
MUSIC_IMG_TIMEOUT = 20
MUSIC_ALLOW_YOUTUBE = os.environ.get("MUSIC_ALLOW_YOUTUBE", "0").strip().lower() in {"1", "true", "yes", "on"}
MUSIC_TMP_PREFIX = "music_"
MUSIC_UA = "Mozilla/5.0 (compatible; LofiVoidCore/1.0)"
_MUSIC_AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg"}
_MUSIC_IMG_EXTS = {".jpg", ".png"}
_MUSIC_CT_AUDIO = {
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a", "audio/aac": ".aac", "audio/ogg": ".ogg", "application/ogg": ".ogg",
}
_MUSIC_CT_IMG = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png"}
_MUSIC_STALE_RE = re.compile(r"^(music_[0-9a-f]{32}.*|m_\d+\..*)$")
MUSIC_DEDUP_LIMIT = 2048
_music_inflight: Set[Tuple[int, int]] = set()
_music_handled: Set[Tuple[int, int]] = set()
_music_handled_order = deque()
_music_sem: Optional[asyncio.Semaphore] = None


class MusicError(Exception):
    """kind: notfound | network | invalid | format | size | auth | other.
    The message is never shown to users (it could hold URLs/keys); only `kind` is."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(detail or kind)
        self.kind = kind


def _clean(value, limit: int) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).strip()[:limit]


def _is_http(url) -> bool:
    return isinstance(url, str) and url.startswith(("http://", "https://"))


def _to_int(value) -> int:
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def _music_json(src: str, url: str, params: dict) -> dict:
    try:
        r = requests.get(url, params=params, timeout=(8, 15), headers={"User-Agent": MUSIC_UA})
    except requests.RequestException as e:
        print(f"[music:{src}] request failed: {type(e).__name__}", flush=True)  # no URL: may hold a key
        raise MusicError("network")
    if r.status_code != 200:
        print(f"[music:{src}] HTTP {r.status_code}", flush=True)
        raise MusicError("network")
    try:
        data = r.json()
    except ValueError:
        print(f"[music:{src}] response was not JSON", flush=True)
        raise MusicError("invalid")
    if not isinstance(data, dict):
        raise MusicError("invalid")
    return data


def _music_find_jamendo(query: str) -> list:
    data = _music_json("jamendo", "https://api.jamendo.com/v3.0/tracks/", {
        "client_id": os.environ.get("JAMENDO_CLIENT_ID", "").strip(), "format": "json", "limit": 5,
        "search": query, "audioformat": "mp32", "imagesize": 300,
    })
    if (data.get("headers") or {}).get("status") == "failed":
        raise MusicError("network")
    results = data.get("results")
    if not isinstance(results, list):
        raise MusicError("invalid")
    out = []
    for t in results:
        if not isinstance(t, dict) or not t.get("audiodownload_allowed") or not _is_http(t.get("audiodownload")):
            continue
        out.append({
            "source": "Jamendo (Creative Commons)", "title": _clean(t.get("name"), 120) or query,
            "artist": _clean(t.get("artist_name"), 120), "album": _clean(t.get("album_name"), 120),
            "year": _clean(t.get("releasedate"), 10)[:4], "duration": _to_int(t.get("duration")),
            "audio_url": t["audiodownload"], "image_url": t.get("image"), "ext_hint": ".mp3",
            "note": _clean(t.get("license_ccurl"), 200),
        })
    return out


def _music_find_deezer(query: str) -> list:
    data = _music_json("deezer", "https://api.deezer.com/search", {"q": query, "limit": 5})
    error = data.get("error")
    if error:
        error_type = error.get("type") if isinstance(error, dict) else "unknown"
        print(f"[music:deezer] API error: {_clean(error_type, 60)}", flush=True)
        raise MusicError("network")
    results = data.get("data")
    if not isinstance(results, list):
        raise MusicError("invalid")
    out = []
    for t in results:
        if not isinstance(t, dict) or not _is_http(t.get("preview")):
            continue
        artist = t.get("artist") if isinstance(t.get("artist"), dict) else {}
        album = t.get("album") if isinstance(t.get("album"), dict) else {}
        out.append({
            "source": "Deezer (preview)", "title": _clean(t.get("title"), 120) or query,
            "artist": _clean(artist.get("name"), 120), "album": _clean(album.get("title"), 120),
            "year": "", "duration": 30, "full_duration": _to_int(t.get("duration")),
            "preview_only": True, "audio_url": t["preview"],
            "image_url": album.get("cover_medium"), "ext_hint": ".mp3",
            "note": "Official short preview; full-length audio is not provided by Deezer search.",
        })
    return out


def _music_find_itunes(query: str) -> list:
    data = _music_json("itunes", "https://itunes.apple.com/search", {
        "term": query, "media": "music", "entity": "song", "limit": 5,
    })
    results = data.get("results")
    if not isinstance(results, list):
        raise MusicError("invalid")
    out = []
    for t in results:
        if not isinstance(t, dict) or not _is_http(t.get("previewUrl")):
            continue
        duration_ms = _to_int(t.get("trackTimeMillis"))
        out.append({
            "source": "iTunes (preview)", "title": _clean(t.get("trackName"), 120) or query,
            "artist": _clean(t.get("artistName"), 120), "album": _clean(t.get("collectionName"), 120),
            "year": _clean(t.get("releaseDate"), 10)[:4], "duration": 30,
            "full_duration": duration_ms // 1000, "preview_only": True,
            "audio_url": t["previewUrl"], "image_url": t.get("artworkUrl100"),
            "ext_hint": ".m4a",
            "note": "Official short preview; full-length audio is not provided by iTunes search.",
        })
    return out


def _music_pick_ext(url: str, ctype: str, kind: str, hint: Optional[str]) -> str:
    exts = _MUSIC_AUDIO_EXTS if kind == "audio" else _MUSIC_IMG_EXTS
    cmap = _MUSIC_CT_AUDIO if kind == "audio" else _MUSIC_CT_IMG
    if ctype.startswith("text/") or "html" in ctype or "json" in ctype or "xml" in ctype:
        raise MusicError("invalid")
    path_ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if path_ext == ".jpeg":
        path_ext = ".jpg"
    if path_ext in exts:
        return path_ext
    if ctype in cmap:
        return cmap[ctype]
    if hint and ctype in ("", "application/octet-stream", "binary/octet-stream"):
        return hint
    raise MusicError("format")


def _music_magic_ok(ext: str, head: bytes) -> bool:
    if ext == ".mp3":
        return head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    if ext == ".m4a":
        return head[4:8] == b"ftyp"
    if ext == ".ogg":
        return head[:4] == b"OggS"
    if ext == ".jpg":
        return head[:2] == b"\xff\xd8"
    if ext == ".png":
        return head[:4] == b"\x89PNG"
    return True


def _music_download(url: str, base: str, kind: str, hint: Optional[str] = None) -> str:
    """Blocking (run in a thread). Streams to `base`+ext with size / time / format checks."""
    limit = MUSIC_MAX_BYTES if kind == "audio" else MUSIC_IMG_MAX_BYTES
    budget = MUSIC_DL_TIMEOUT if kind == "audio" else MUSIC_IMG_TIMEOUT
    started = time.time()
    path = None
    try:
        with requests.get(url, stream=True, timeout=(8, 20), headers={"User-Agent": MUSIC_UA}) as r:
            if r.status_code != 200:
                raise MusicError("network")
            ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            ext = _music_pick_ext(url, ctype, kind, hint)
            if _to_int(r.headers.get("Content-Length")) > limit:
                raise MusicError("size")
            path = base + ext
            size = 0
            with open(path, "wb") as f:
                for chunk in r.iter_content(65536):
                    if not chunk:
                        continue
                    if size == 0 and not _music_magic_ok(ext, chunk[:16]):
                        raise MusicError("invalid")
                    size += len(chunk)
                    if size > limit:
                        raise MusicError("size")
                    if time.time() - started > budget:
                        raise MusicError("network", "timeout")
                    f.write(chunk)
    except requests.RequestException as e:
        print(f"[music] download failed: {type(e).__name__}", flush=True)
        raise MusicError("network")
    if not path or size == 0:
        raise MusicError("invalid")
    return path


def _music_youtube(query: str, base: str):
    """Opt-in tier. No cookies, no browser profile, no external binary (yt-dlp python module)."""
    try:
        import yt_dlp
    except ImportError:
        raise MusicError("other", "yt-dlp missing")
    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]", "outtmpl": base + ".%(ext)s",
        "noplaylist": True, "quiet": True, "no_warnings": True, "noprogress": True,
        "max_filesize": MUSIC_MAX_BYTES, "socket_timeout": 20, "retries": 2,
    }
    node = shutil.which("node")
    if node:  # newer yt-dlp can use Node as its JS runtime; older versions ignore the key
        opts["js_runtimes"] = {"node": {"path": node}}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch1:{query}", download=True)
    except Exception as e:
        low = str(e).lower()
        print(f"[music:youtube] {type(e).__name__}", flush=True)
        if "sign in" in low or "not a bot" in low or "confirm you" in low or "cookies" in low:
            raise MusicError("auth")
        raise MusicError("network")
    entries = [x for x in ((info or {}).get("entries") or [info]) if x]
    if not entries:
        raise MusicError("notfound")
    entry = entries[0]
    path = next((p for p in sorted(glob.glob(glob.escape(base) + ".*"))
                 if os.path.splitext(p)[1].lower() in _MUSIC_AUDIO_EXTS), None)
    if not path:
        raise MusicError("format")
    track = {
        "source": "YouTube", "title": _clean(entry.get("title"), 120) or query,
        "artist": _clean(entry.get("uploader") or entry.get("channel"), 120), "album": "", "year": "",
        "duration": _to_int(entry.get("duration")), "note": "",
    }
    cover = None
    thumbnail = entry.get("thumbnail")
    thumbnails = entry.get("thumbnails")
    if not _is_http(thumbnail) and isinstance(thumbnails, list):
        thumbnail = next((x.get("url") for x in reversed(thumbnails)
                          if isinstance(x, dict) and _is_http(x.get("url"))), None)
    if _is_http(thumbnail):
        try:
            cover = _music_download(thumbnail, base + "_cover", "image")
        except MusicError:
            cover = None
    return track, path, cover


def _music_cleanup(base: str) -> None:
    for p in glob.glob(glob.escape(base) + "*"):
        try:
            os.remove(p)
        except OSError as e:
            print(f"[music] temporary file cleanup failed: {type(e).__name__}", flush=True)


def _music_cleanup_stale(max_age: int = 600) -> None:
    now = time.time()
    try:
        names = os.listdir(TMP_DIR)
    except OSError:
        return
    for name in names:
        p = os.path.join(TMP_DIR, name)
        try:
            if _MUSIC_STALE_RE.match(name) and now - os.path.getmtime(p) > max_age:
                os.remove(p)
        except OSError as e:
            print(f"[music] stale temporary file cleanup failed: {type(e).__name__}", flush=True)


def _music_fetch(query: str, base: str):
    """Blocking. Returns (track, audio_path, cover_path|None) or raises MusicError."""
    finders = []
    if os.environ.get("JAMENDO_CLIENT_ID", "").strip():
        finders.append(_music_find_jamendo)
    finders.extend((_music_find_deezer, _music_find_itunes))
    errors = []
    for finder in finders:
        try:
            tracks = finder(query)
        except MusicError as e:
            print(f"[music:{finder.__name__}] search failed: {e.kind}", flush=True)
            errors.append(e)
            continue
        if not tracks:
            print(f"[music:{finder.__name__}] no playable results", flush=True)
            errors.append(MusicError("notfound"))
            continue
        for track in tracks[:3]:
            try:
                audio = _music_download(track["audio_url"], base, "audio", track.get("ext_hint"))
            except MusicError as e:
                print(f"[music:{track['source']}] audio download failed: {e.kind}", flush=True)
                errors.append(e)
                _music_cleanup(base)
                continue
            cover = None
            if _is_http(track.get("image_url")):
                try:
                    cover = _music_download(track["image_url"], base + "_cover", "image")
                except MusicError as e:
                    print(f"[music:{track['source']}] artwork download failed: {e.kind}", flush=True)
                    cover = None
            return track, audio, cover
    if MUSIC_ALLOW_YOUTUBE:
        try:
            return _music_youtube(query, base)
        except MusicError as e:
            errors.append(e)
            _music_cleanup(base)
    raise MusicError(_music_worst(errors))


def _music_worst(errors) -> str:
    kinds = {e.kind for e in errors}
    main = next((k for k in ("size", "format", "invalid", "network") if k in kinds), "notfound")
    return main + ("+auth" if "auth" in kinds else "")


def _music_error_text(kind: str) -> str:
    base, _, extra = kind.partition("+")
    msg = {
        "notfound": "❌ Song nahi mila",
        "network": "❌ Music source abhi unavailable hai (network/timeout), thodi der baad try karo",
        "invalid": "❌ Source se invalid response aaya, dobara try karo",
        "format": "❌ Is source ka audio format supported nahi hai",
        "size": f"❌ File bahut badi hai (limit {MUSIC_MAX_MB} MB)",
    }.get(base, "❌ Music fail, baad me try karo")
    if extra == "auth":
        msg += "\n⚠️ YouTube ne sign-in verification maanga — is server se YouTube source use nahi ho sakta"
    return msg


def _music_caption(t: dict) -> str:
    lines = [f"🎧 {t['title']}"]
    if t.get("artist"):
        lines.append(f"🎤 {t['artist']}")
    if t.get("album"):
        lines.append(f"💿 {t['album']}")
    if t.get("year"):
        lines.append(f"📅 {t['year']}")
    dur = t.get("duration")
    if dur:
        lines.append(f"{'⏱ Preview' if t.get('preview_only') else '⏱'} · {dur // 60}:{dur % 60:02d}")
    full_dur = t.get("full_duration")
    if t.get("preview_only") and full_dur:
        lines.append(f"ℹ️ Full track duration · {full_dur // 60}:{full_dur % 60:02d}")
    lines.append(f"📻 {t['source']}")
    if t.get("note"):
        lines.append(f"ℹ️ {t['note']}")
    return lofi("\n".join(lines))[:1024]


@register("lmusic", "music")
async def cmd_music(event, arg):
    global _music_sem
    query = re.sub(r"\s+", " ", arg or "").strip()
    if not query:
        return await say(event, f"❌ Usage → {PREFIX}music <song name>")
    if len(query) > 150:
        return await say(event, "❌ Song name bahut lamba hai (max 150 characters)")
    key = (event.chat_id, event.id)
    if key in _music_inflight or key in _music_handled:
        return
    _music_inflight.add(key)
    if len(_music_handled_order) >= MUSIC_DEDUP_LIMIT:
        _music_handled.discard(_music_handled_order.popleft())
    _music_handled_order.append(key)
    _music_handled.add(key)
    base = os.path.join(TMP_DIR, f"{MUSIC_TMP_PREFIX}{uuid.uuid4().hex}")
    status = None
    try:
        status = await say(event, "⚡ searching & downloading...")
        if _music_sem is None:
            _music_sem = asyncio.Semaphore(2)
        async with _music_sem:
            track, audio, cover = await asyncio.to_thread(_music_fetch, query, base)
        attrs = [types.DocumentAttributeAudio(
            duration=track.get("duration") or 0, title=track["title"][:100],
            performer=(track.get("artist") or "")[:100] or None)]
        await client.send_file(event.chat_id, audio, caption=_music_caption(track), attributes=attrs,
                               thumb=cover, parse_mode=None, force_document=False)
    except FloodWaitError:
        raise
    except MusicError as e:
        return await say(event, _music_error_text(e.kind))
    except Exception as e:
        print(f"[music] send failed: {type(e).__name__}", flush=True)
        return await say(event, "❌ Music bhejna fail hua, baad me try karo")
    finally:
        _music_inflight.discard(key)
        _music_cleanup(base)
    if status is not None:  # sent OK -> remove the "searching" message
        try:
            await status.delete()
        except Exception:
            pass


# ═════════════════════ BANNER ═════════════════════
@register("lbanner", "banner", needs_reply=True)
async def cmd_banner(event, _):
    r = await event.get_reply_message()
    if not r or not (r.photo or r.document):
        return await say(event, "❌ Kisi photo/gif par reply karo")
    ext = ".mp4" if (r.document and "video" in (r.document.mime_type or "")) else ".jpg"
    await r.download_media(file=BANNER_FILE)
    _save(BANNER_META, {"ext": ext})
    await say(event, "✅ Menu banner set")


@register("lrembanner", "rembanner")
async def cmd_rembanner(event, _):
    for p in (BANNER_FILE, BANNER_META):
        try:
            os.remove(p)
        except Exception:
            pass
    await say(event, "✅ Banner removed")


# ═════════════════════ DISPATCH ═════════════════════
@client.on(events.NewMessage)
async def dispatcher(event):
    text = event.raw_text
    if not text or not text.startswith(PREFIX):
        return
    sender = event.sender_id
    if not is_admin(sender):
        return

    parts = text[1:].strip().split(maxsplit=1)
    if not parts:
        return
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    data = commands.get(cmd)
    if not data:
        return

    if data["name"].lstrip("l") in OWNER_ONLY or cmd in OWNER_ONLY:
        if not is_owner(sender):
            return await say(event, "❌ Sirf owner ke liye")
    if data["group_only"] and not event.is_group:
        return await say(event, "⚠️ Group only command")
    if data["needs_reply"] and not event.is_reply and not arg:
        return await say(event, f"❌ Reply karo ya target do\n👉 {PREFIX}{cmd} @user / id")

    try:
        await data["func"](event, arg)
    except FloodWaitError as e:
        await say(event, f"⏳ FloodWait → {e.seconds}s")
    except Exception as e:
        print(f"[cmd:{cmd}] {type(e).__name__}: {e}", flush=True)
        await say(event, f"❌ Error → {str(e)[:60]}")


def _remember_slide_message(event) -> bool:
    message_key = (event.chat_id, event.id)
    if message_key in slide_processed_messages:
        return False
    if len(slide_processed_order) >= SLIDE_DEDUP_LIMIT:
        slide_processed_messages.discard(slide_processed_order.popleft())
    slide_processed_order.append(message_key)
    slide_processed_messages.add(message_key)
    return True


async def _send_slide_reply(event, response: str, sender_id: int) -> None:
    while True:
        try:
            await event.reply(response, parse_mode="html")
            return
        except FloodWaitError as e:
            print(f"[slide:{sender_id}] FloodWait {e.seconds}s; retrying", flush=True)
            await asyncio.sleep(e.seconds)


def _format_slide_template(sender_id: int, sender, template: str) -> str:
    username = getattr(sender, "username", None)
    if username:
        mention = "@" + html.escape(username)
    else:
        display_name = html.escape(getattr(sender, "first_name", None) or "user")
        mention = f'<a href="tg://user?id={sender_id}">@{display_name}</a>'
    return template.replace("@user", mention)


def _make_slide_response(sender_id: int, sender) -> str:
    return _format_slide_template(sender_id, sender, random.choice(SLIDE_TEMPLATES))


def _remember_cslide_message(event) -> bool:
    message_key = (event.chat_id, event.id)
    if message_key in _cslide_processed or message_key in _cslide_busy:
        return False
    _cslide_busy.add(message_key)
    if len(_cslide_processed_order) >= CSLIDE_DEDUP_LIMIT:
        _cslide_processed.discard(_cslide_processed_order.popleft())
    _cslide_processed_order.append(message_key)
    _cslide_processed.add(message_key)
    return True


@client.on(events.NewMessage(incoming=True))
async def slide_auto_reply(event):
    sender_id = event.sender_id
    if (
        not sender_id
        or event.out
        or sender_id == ME_ID
        or getattr(event.message, "action", None) is not None
    ):
        return

    sender = event.sender
    if sender is not None and getattr(sender, "bot", False):
        return

    if sender_id in slide_users:
        try:
            if _remember_slide_message(event):
                response = _make_slide_response(sender_id, sender)
                await _send_slide_reply(event, response, sender_id)
        except Exception as e:
            print(f"[slide:{sender_id}] {type(e).__name__}: {e}", flush=True)
        return

    if not event.is_group:
        return

    state = _cslide_state()
    if not state.get("active"):
        return
    target_id = state.get("target_user_id")
    if type(target_id) is not int or sender_id != target_id:
        return

    if not _remember_cslide_message(event):
        return

    message_key = (event.chat_id, event.id)
    task = asyncio.current_task()
    if task is not None:
        _cslide_tasks[message_key] = task
    try:
        # Deactivation or re-targeting may have happened while resolving the sender.
        state = _cslide_state()
        if not state.get("active") or state.get("target_user_id") != sender_id:
            return
        response = _make_slide_response(sender_id, sender)
        await _send_slide_reply(event, response, sender_id)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        print(f"[cslide:{sender_id}] {type(e).__name__}: {e}", flush=True)
    finally:
        if _cslide_tasks.get(message_key) is task:
            _cslide_tasks.pop(message_key, None)
        _cslide_busy.discard(message_key)


@client.on(events.NewMessage(outgoing=True))
async def auto_react(event):
    if not auto_react_emoji:
        return
    try:
        await client(functions.messages.SendReactionRequest(
            peer=event.chat_id, msg_id=event.id,
            reaction=[types.ReactionEmoji(emoticon=auto_react_emoji)],
        ))
    except (FloodWaitError, RPCError, Exception):
        pass


async def main():
    global ME_ID
    global _instance_lock
    _instance_lock = open(os.path.join(DATA_DIR, ".lofi_core.lock"), "a")
    _music_cleanup_stale()
    fcntl.flock(_instance_lock, fcntl.LOCK_EX)
    await client.connect()
    if not await client.is_user_authorized():
        print("SESSION_INVALID", flush=True)
        sys.exit(3)
    me = await client.get_me()
    ME_ID = me.id
    print(f"READY {ACCOUNT_TAG} {me.first_name} ({me.id}) owner={OWNER_ID}", flush=True)
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
