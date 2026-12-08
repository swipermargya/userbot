#!/usr/bin/env python3
# ────────────────────────────────────────────────
#   LOFI VOID CORE · clean userbot (hosted mode)
#   Ek process = ek account. Hoster isko env vars se start karta hai.
# ────────────────────────────────────────────────
import asyncio
import ast
from collections import deque
import html
import json
import operator
import os
import random
import re
import sys
import time
from typing import Dict, Optional, Set, Tuple

import requests
from telethon import TelegramClient, events, functions, types
from telethon.errors import FloodWaitError, RPCError
from telethon.sessions import StringSession

# ───────────── config (hoster se aata hai) ─────────────
API_ID = int(os.environ["LOFI_API_ID"])
API_HASH = os.environ["LOFI_API_HASH"]
SESSION_STRING = os.environ["LOFI_SESSION"]
OWNER_ID = int(os.environ["LOFI_OWNER_ID"])
PREFIX = os.environ.get("LOFI_PREFIX", "~")[:1] or "~"
DATA_DIR = os.environ.get("LOFI_DATA_DIR", "./data")
ACCOUNT_TAG = os.environ.get("LOFI_TAG", "U000")

os.makedirs(DATA_DIR, exist_ok=True)
TMP_DIR = os.path.join(DATA_DIR, "tmp")
os.makedirs(TMP_DIR, exist_ok=True)

ADMINS_FILE = os.path.join(DATA_DIR, "admins.json")
NOTES_FILE = os.path.join(DATA_DIR, "notes.json")
BANNER_FILE = os.path.join(DATA_DIR, "banner.bin")
BANNER_META = os.path.join(DATA_DIR, "banner.json")
SLIDE_USERS_FILE = os.path.join(DATA_DIR, "slide_users.json")
SLIDE_CONSENTS_FILE = os.path.join(DATA_DIR, "slide_consents.json")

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
_slide_consents_data = _load(SLIDE_CONSENTS_FILE, [])
slide_consents: Set[int] = set()
if isinstance(_slide_consents_data, list):
    slide_consents = {uid for uid in _slide_consents_data if type(uid) is int and uid > 0}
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
        f"✦ Slide System\n"
        f"  {p}slide · {p}stopslide · {p}slidelist\n"
        f"  Target opt-in: private {p}slideconsent · opt-out: {p}slideconsent stop\n"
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
    await (event.edit(text) if event.out else event.reply(text))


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
    if token.lstrip("-").isdigit():
        uid = int(token)
        return uid if uid > 0 else None

    target = await get_target(event, token)
    if target and isinstance(target, types.User) and not target.bot:
        return target.id
    return None


@register("slide", needs_reply=True)
async def cmd_slide(event, arg):
    uid = await _slide_target_id(event, arg)
    if uid is None:
        return await say(event, f"❌ User nahi mila\n👉 Reply karo ya {PREFIX}slide @username / id")
    if uid not in slide_consents:
        return await say(
            event,
            f"❌ Target ne opt-in nahi kiya.\n"
            f"👉 Target ko private me {PREFIX}slideconsent bhejna hoga.",
        )
    slide_users.add(uid)
    _save(SLIDE_USERS_FILE, sorted(slide_users))
    await say(event, f"✅ Slide auto-reply ON → {uid}")


@register("stopslide", needs_reply=True)
async def cmd_stopslide(event, arg):
    uid = await _slide_target_id(event, arg)
    if uid is None:
        return await say(event, f"❌ User nahi mila\n👉 Reply karo ya {PREFIX}stopslide @username / id")
    if uid not in slide_users:
        return await say(event, f"SLIDE STOPPED\nUser ID: {uid}\nStatus: Automatic replies were not active.")
    slide_users.remove(uid)
    _save(SLIDE_USERS_FILE, sorted(slide_users))
    await say(event, f"SLIDE STOPPED\nUser: {uid}\nStatus: Automatic replies disabled.")


@register("slidelist")
async def cmd_slidelist(event, _):
    rows = []
    for index, uid in enumerate(sorted(slide_users), 1):
        display = "—"
        status = "ACTIVE" if uid in slide_consents else "CONSENT REQUIRED"
        try:
            user = await client.get_entity(uid)
            username = getattr(user, "username", None)
            first_name = getattr(user, "first_name", None)
            display = f"@{username}" if username else (first_name or "—")
        except Exception as e:
            print(f"[slidelist:{uid}] {type(e).__name__}: {e}", flush=True)
        rows.append(f"{index}. {display}\n   ID: {uid}\n   Status: {status}")
    body = "\n\n".join(rows) or "No active Slide users."
    active_count = len(slide_users & slide_consents)
    await say(event, f"SLIDE AUTO-REPLY LIST\n\n{body}\n\nTotal Active: {active_count}")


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


@register("lmusic", "music")
async def cmd_music(event, arg):
    if not arg:
        return await say(event, f"❌ Usage → {PREFIX}music <song name>")
    try:
        import yt_dlp
    except ImportError:
        return await say(event, "❌ yt_dlp install nahi hai")
    await say(event, "⚡ searching & downloading...")
    out = os.path.join(TMP_DIR, f"m_{int(time.time())}")
    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": out + ".%(ext)s", "noplaylist": True, "quiet": True,
        "match_filter": yt_dlp.utils.match_filter_func("duration < 900"),
    }

    def run():
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch1:{arg}", download=True)
            return info["entries"][0] if "entries" in info else info

    try:
        info = await asyncio.to_thread(run)
        path = next((os.path.join(TMP_DIR, f) for f in os.listdir(TMP_DIR)
                     if f.startswith(os.path.basename(out))), None)
        if not path:
            return await say(event, "❌ Song nahi mila (15 min se chhota hona chahiye)")
        if event.out:
            await event.delete()
        await client.send_file(event.chat_id, path, caption=lofi(f"🎧 {info.get('title', '')}"))
    except Exception as e:
        await say(event, f"❌ Music fail → {str(e)[:60]}")
    finally:
        for f in os.listdir(TMP_DIR):
            if f.startswith(os.path.basename(out)):
                try:
                    os.remove(os.path.join(TMP_DIR, f))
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


@client.on(events.NewMessage(incoming=True))
async def slide_auto_reply(event):
    sender_id = event.sender_id
    if (
        not sender_id
        or sender_id == ME_ID
        or getattr(event.message, "action", None) is not None
    ):
        return

    try:
        text = (event.raw_text or "").strip().casefold()
        consent_command = f"{PREFIX}slideconsent".casefold()
        is_consent_message = event.is_private and text in {
            consent_command,
            f"{consent_command} stop",
        }

        if is_consent_message:
            sender = event.sender or await event.get_sender()
            if not isinstance(sender, types.User) or sender.bot:
                return
            if not _remember_slide_message(event):
                return

            if text == consent_command:
                slide_consents.add(sender_id)
                _save(SLIDE_CONSENTS_FILE, sorted(slide_consents))
                await _send_slide_reply(
                    event,
                    "✅ Slide opt-in saved. The account owner can now enable replies for you.",
                    sender_id,
                )
            else:
                slide_consents.discard(sender_id)
                if sender_id in slide_users:
                    slide_users.remove(sender_id)
                    _save(SLIDE_USERS_FILE, sorted(slide_users))
                _save(SLIDE_CONSENTS_FILE, sorted(slide_consents))
                await _send_slide_reply(
                    event,
                    "✅ Slide opt-in removed. Automatic replies are disabled in all chats.",
                    sender_id,
                )
            return

        if sender_id not in slide_users or sender_id not in slide_consents:
            return

        sender = event.sender
        if sender is not None and getattr(sender, "bot", False):
            return
        if not _remember_slide_message(event):
            return

        template = random.choice(SLIDE_TEMPLATES)
        username = getattr(sender, "username", None)
        if username:
            mention = "@" + html.escape(username)
        else:
            display_name = html.escape(getattr(sender, "first_name", None) or "user")
            mention = f'<a href="tg://user?id={sender_id}">@{display_name}</a>'
        response = template.replace("@user", mention)
        await _send_slide_reply(event, response, sender_id)
    except Exception as e:
        print(f"[slide:{sender_id}] {type(e).__name__}: {e}", flush=True)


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
