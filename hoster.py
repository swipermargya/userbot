#!/usr/bin/env python3
# ────────────────────────────────────────────────
#   LOFI GWD · Userbot Hoster
#   Manager bot: owner-id puchta hai, session leta hai (OTP ya string),
#   phir har account ke liye alag process me lofi_core.py chalata hai.
# ────────────────────────────────────────────────
import asyncio
import html
import io
import os
import re
import sqlite3
import sys
import time
import zipfile
from typing import Dict, List, Optional

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from telethon import Button, TelegramClient, events, functions
from telethon.errors import (
    ApiIdInvalidError, FloodWaitError, MessageNotModifiedError, PasswordHashInvalidError,
    PhoneCodeExpiredError, PhoneCodeInvalidError, PhoneNumberBannedError,
    PhoneNumberFloodError, PhoneNumberInvalidError, SendCodeUnavailableError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession

try:
    import psutil
except ImportError:  # optional
    psutil = None

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, ".env"))

BOT_TOKEN = os.environ["BOT_TOKEN"]
API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
HOSTER_OWNER = int(os.environ["OWNER_ID"])
MAX_PER_USER = int(os.environ.get("MAX_PER_USER", "2"))
MAX_TOTAL = int(os.environ.get("MAX_TOTAL", "40"))
DEFAULT_PREFIX = os.environ.get("DEFAULT_PREFIX", "~")[:1] or "~"

DATA = os.path.join(BASE, "data")
ACC_DIR = os.path.join(DATA, "accounts")
os.makedirs(ACC_DIR, exist_ok=True)
CORE = os.path.join(BASE, "lofi_core.py")
BOOT = time.time()


# ───────────── encryption ─────────────
def _fernet() -> Fernet:
    key = os.environ.get("FERNET_KEY")
    if not key:
        kp = os.path.join(DATA, "secret.key")
        if not os.path.exists(kp):
            with open(kp, "wb") as f:
                f.write(Fernet.generate_key())
            os.chmod(kp, 0o600)
        key = open(kp, "rb").read().decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


FERNET = _fernet()


def enc(s: str) -> str:
    return FERNET.encrypt(s.encode()).decode()


def dec(s: str) -> str:
    return FERNET.decrypt(s.encode()).decode()


# ───────────── database ─────────────
class DB:
    def __init__(self, path):
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
            CREATE TABLE IF NOT EXISTS accounts(
                tag TEXT PRIMARY KEY, host_uid INTEGER, owner_id INTEGER, tg_id INTEGER,
                name TEXT, session TEXT, prefix TEXT, autostart INTEGER DEFAULT 1, created INTEGER);
            CREATE TABLE IF NOT EXISTS sudo(uid INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS banned(uid INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS users(
                uid INTEGER PRIMARY KEY, status TEXT NOT NULL DEFAULT 'pending',
                name TEXT, username TEXT, lang TEXT, requested INTEGER, decided INTEGER,
                notified INTEGER DEFAULT 0);   -- notified: 0 no, 1 sent, 2 sending
        """)
        # purane hosted users ko approved maan lo (existing sessions/accounts na tootein)
        self.c.execute("INSERT OR IGNORE INTO users(uid,status,requested,decided,notified) "
                       "SELECT DISTINCT host_uid,'approved',created,created,1 FROM accounts "
                       "WHERE host_uid IS NOT NULL")
        self.c.execute("UPDATE users SET notified=0 WHERE notified=2")  # crash ke waqt adhoora notify
        self.c.commit()
        for col in ("api_id INTEGER", "api_hash TEXT"):  # purane DB ke liye migration
            try:
                self.c.execute(f"ALTER TABLE accounts ADD COLUMN {col}")
                self.c.commit()
            except sqlite3.OperationalError:
                pass

    def q(self, sql, *a):
        cur = self.c.execute(sql, a)
        self.c.commit()
        return cur

    def accounts(self, host_uid=None) -> List[sqlite3.Row]:
        if host_uid is None:
            return self.q("SELECT * FROM accounts ORDER BY tag").fetchall()
        return self.q("SELECT * FROM accounts WHERE host_uid=? ORDER BY tag", host_uid).fetchall()

    def get(self, tag) -> Optional[sqlite3.Row]:
        return self.q("SELECT * FROM accounts WHERE tag=?", tag).fetchone()

    def by_tg(self, tg_id) -> Optional[sqlite3.Row]:
        return self.q("SELECT * FROM accounts WHERE tg_id=?", tg_id).fetchone()

    def new_tag(self) -> str:
        rows = self.q("SELECT tag FROM accounts").fetchall()
        n = max([int(r["tag"][1:]) for r in rows] or [0]) + 1
        return f"U{n:03d}"

    def add(self, host_uid, owner_id, tg_id, name, session, prefix, api_id, api_hash) -> str:
        tag = self.new_tag()
        self.q("INSERT INTO accounts(tag,host_uid,owner_id,tg_id,name,session,prefix,autostart,created,api_id,api_hash)"
               " VALUES(?,?,?,?,?,?,?,1,?,?,?)",
               tag, host_uid, owner_id, tg_id, name, enc(session), prefix, int(time.time()), api_id, enc(api_hash))
        return tag

    def set(self, tag, col, val):
        assert col in {"owner_id", "prefix", "autostart", "name"}
        self.q(f"UPDATE accounts SET {col}=? WHERE tag=?", val, tag)

    def delete(self, tag):
        self.q("DELETE FROM accounts WHERE tag=?", tag)

    def is_sudo(self, uid) -> bool:
        return bool(self.q("SELECT 1 FROM sudo WHERE uid=?", uid).fetchone())

    def is_banned(self, uid) -> bool:
        return bool(self.q("SELECT 1 FROM banned WHERE uid=?", uid).fetchone())

    # ----- owner approval -----
    def user_status(self, uid) -> Optional[str]:
        row = self.user(uid)
        return row["status"] if row else None

    def user(self, uid) -> Optional[sqlite3.Row]:
        return self.q("SELECT * FROM users WHERE uid=?", uid).fetchone()

    def add_pending(self, uid, name, username, lang) -> bool:
        cur = self.q("INSERT OR IGNORE INTO users(uid,status,name,username,lang,requested,notified)"
                     " VALUES(?,'pending',?,?,?,?,0)", uid, name, username, lang, int(time.time()))
        return cur.rowcount == 1

    def claim_notify(self, uid) -> bool:
        """Sirf ek caller ko True milta hai -> duplicate owner notification nahi jaata."""
        cur = self.q("UPDATE users SET notified=2 WHERE uid=? AND status='pending' AND notified=0", uid)
        return cur.rowcount == 1

    def set_notified(self, uid, val: int):
        self.q("UPDATE users SET notified=? WHERE uid=?", val, uid)

    def decide(self, uid, status) -> bool:
        assert status in {"approved", "rejected"}
        cur = self.q("UPDATE users SET status=?, decided=? WHERE uid=? AND status='pending'",
                     status, int(time.time()), uid)
        return cur.rowcount == 1

    def pending_unnotified(self) -> List[sqlite3.Row]:
        return self.q("SELECT * FROM users WHERE status='pending' AND notified=0 ORDER BY requested").fetchall()


db = DB(os.path.join(DATA, "hoster.db"))


def is_staff(uid: int) -> bool:
    return uid == HOSTER_OWNER or db.is_sudo(uid)


def can_manage(uid: int, row) -> bool:
    return bool(row) and (row["host_uid"] == uid or is_staff(uid))


# ───────────── process runner ─────────────
class Runner:
    def __init__(self):
        self.procs: Dict[str, asyncio.subprocess.Process] = {}
        self.started: Dict[str, float] = {}
        self.crashes: Dict[str, List[float]] = {}

    def log_path(self, tag):
        d = os.path.join(ACC_DIR, tag)
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "log.txt")

    def running(self, tag) -> bool:
        p = self.procs.get(tag)
        return bool(p and p.returncode is None)

    async def start(self, tag) -> bool:
        if self.running(tag):
            return True
        row = db.get(tag)
        if not row:
            return False
        lp = self.log_path(tag)
        try:  # log chhota rakho
            if os.path.getsize(lp) > 512_000:
                tail = open(lp, "rb").read()[-100_000:]
                open(lp, "wb").write(tail)
        except OSError:
            pass
        env = {k: v for k, v in os.environ.items() if k not in {"BOT_TOKEN", "FERNET_KEY"}}
        acc_id = row["api_id"] or API_ID
        acc_hash = dec(row["api_hash"]) if row["api_hash"] else API_HASH
        env.update(
            LOFI_API_ID=str(acc_id), LOFI_API_HASH=acc_hash,
            LOFI_SESSION=dec(row["session"]), LOFI_OWNER_ID=str(row["owner_id"]),
            LOFI_PREFIX=row["prefix"], LOFI_TAG=tag,
            LOFI_DATA_DIR=os.path.join(ACC_DIR, tag), PYTHONUNBUFFERED="1",
        )
        logf = open(lp, "ab")
        logf.write(f"\n--- start {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n".encode())
        logf.flush()
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, CORE, env=env, stdout=logf, stderr=logf,
                cwd=os.path.join(ACC_DIR, tag),
            )
        finally:
            logf.close()
        self.procs[tag] = proc
        self.started[tag] = time.time()
        db.set(tag, "autostart", 1)
        return True

    async def stop(self, tag, remember=True):
        proc = self.procs.pop(tag, None)
        self.started.pop(tag, None)
        if remember and db.get(tag):
            db.set(tag, "autostart", 0)
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 6)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()

    async def restart(self, tag):
        await self.stop(tag, remember=False)
        return await self.start(tag)

    def uptime(self, tag) -> str:
        t = self.started.get(tag)
        return fmt_dur(time.time() - t) if t and self.running(tag) else "—"

    def tail(self, tag, n=25) -> str:
        try:
            with open(self.log_path(tag), "rb") as f:
                data = f.read()[-6000:].decode("utf-8", "replace")
        except OSError:
            return ""
        return "\n".join(data.strip().splitlines()[-n:])

    async def wait_ready(self, tag, since: int, timeout=20) -> str:
        """READY / INVALID / DEAD / TIMEOUT"""
        end = time.time() + timeout
        while time.time() < end:
            try:
                with open(self.log_path(tag), "rb") as f:
                    f.seek(since)
                    chunk = f.read().decode("utf-8", "replace")
            except OSError:
                chunk = ""
            if "READY" in chunk:
                return "READY"
            if "SESSION_INVALID" in chunk:
                return "INVALID"
            if not self.running(tag):
                return "DEAD"
            await asyncio.sleep(1)
        return "TIMEOUT"


runner = Runner()


def fmt_dur(sec: float) -> str:
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    return (f"{d}d " if d else "") + (f"{h}h " if h or d else "") + f"{m}m {s}s"


# ───────────── look & feel ─────────────
E = html.escape


def card(body: str, title: str = "LOFI GWD") -> str:
    return (
        f"୨ৎ ⁘ <b>{E(title)}</b> ⁘ ᭡\n"
        "╭ ⋆.☆ ─────────────\n\n"
        f"{body}\n\n"
        "╰─────────── ⋆˚☆\n"
        "᭡ <i>made for a softer orbit</i> ୨ৎ"
    )


def B(text, data):
    return Button.inline(text, data.encode())


def home_buttons(uid):
    rows = [
        [B("➕ Host Userbot", "host"), B("📂 My Accounts", "list")],
        [B("💠 Health", "health"), B("❓ Help", "help")],
    ]
    if is_staff(uid):
        rows.append([B("🛠 Admin", "admin")])
    return rows


def home_card(uid):
    mine = db.accounts(uid)
    run = sum(1 for r in mine if runner.running(r["tag"]))
    body = (
        "Apna userbot yahan host karo — owner ID do, login karo, bas ho gaya.\n\n"
        f"📂 Tumhare accounts: <b>{len(mine)}</b>   🟢 Running: <b>{run}</b>"
    )
    return card(body), home_buttons(uid)


def status_icon(tag):
    return "🟢" if runner.running(tag) else "🔴"


def acc_card(row):
    tag = row["tag"]
    run = runner.running(tag)
    body = (
        f"👤 <b>{E(row['name'])}</b>\n"
        f"🏷 Tag · <code>{tag}</code>\n"
        f"🆔 Account · <code>{row['tg_id']}</code>\n"
        f"🧩 API ID · <code>{row['api_id'] or 'default'}</code>\n"
        f"👑 Owner · <code>{row['owner_id']}</code>\n"
        f"🔑 Prefix · <code>{E(row['prefix'])}</code>\n"
        f"{'🟢 Running' if run else '🔴 Stopped'} · ⏱ {runner.uptime(tag)}"
    )
    btn = [
        [B("▶️ Start", f"start:{tag}"), B("⏹ Stop", f"stop:{tag}"), B("🔁 Restart", f"restart:{tag}")],
        [B("📜 Logs", f"logs:{tag}"), B("⚙️ Settings", f"set:{tag}")],
        [B("🗑 Remove", f"rm:{tag}"), B("⬅️ Back", "list")],
    ]
    return card(body, f"{tag} · ACCOUNT"), btn


# ───────────── bot + state ─────────────
bot = TelegramClient(os.path.join(DATA, "hoster_bot"), API_ID, API_HASH)
bot.parse_mode = "html"
STATE: Dict[int, dict] = {}   # uid -> {"step","msg","ts",...}


async def drop_state(uid):
    st = STATE.pop(uid, None)
    if st and st.get("client"):
        try:
            await st["client"].disconnect()
        except Exception:
            pass


async def show(uid, st, text, buttons):
    """Pehle wala panel edit karo, na ho paye to naya bhejo."""
    mid = st.get("msg") if st else None
    if mid:
        try:
            await bot.edit_message(uid, mid, text, buttons=buttons)
            return mid
        except MessageNotModifiedError:
            return mid
        except Exception:
            pass
    m = await bot.send_message(uid, text, buttons=buttons)
    if st is not None:
        st["msg"] = m.id
    return m.id


async def notify(uid, text):
    try:
        await bot.send_message(uid, card(text, "ALERT"))
    except Exception:
        pass


# ───────────── owner approval ─────────────
_deny_ts: Dict[int, float] = {}   # pending/rejected users ko spam reply na jaye


def approval_card(row, final: Optional[str] = None) -> str:
    uid = row["uid"]
    uname = f"@{E(row['username'])}" if row["username"] else "—"
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["requested"] or time.time()))
    body = (
        f"👤 Name · <b>{E(row['name'] or '—')}</b>\n"
        f"🔗 Username · {uname}\n"
        f"🆔 ID · <code>{uid}</code>\n"
        f"🌐 Language · {E(row['lang'] or '—')}\n"
        f"🕒 Requested · {when}\n"
        f'👁 <a href="tg://user?id={uid}">Open profile</a>'
    )
    if final:
        body += f"\n\n{'✅' if final == 'approved' else '🚫'} <b>{final.upper()}</b>"
    return card(body, "NEW USER REQUEST")


async def notify_owner(uid) -> None:
    """Pending user ke liye owner ko ek hi baar Approve/Reject card bhejo."""
    if not db.claim_notify(uid):
        return
    row = db.user(uid)
    try:
        await bot.send_message(HOSTER_OWNER, approval_card(row),
                               buttons=[[B("✅ Approve", f"ap:{uid}"), B("❌ Reject", f"rj:{uid}")]])
        db.set_notified(uid, 1)
    except Exception as e:  # owner ne bot start nahi kiya ho sakta hai -> baad me dobara try hoga
        db.set_notified(uid, 0)
        print(f"[approval] owner notify failed: {type(e).__name__}", flush=True)


async def gate(uid, get_sender) -> str:
    """'ok' | 'pending' | 'rejected'. Naye user ko pending banata hai aur owner ko batata hai."""
    if is_staff(uid):
        return "ok"
    status = db.user_status(uid)
    if status == "approved":
        return "ok"
    if status is None:
        try:
            sender = await get_sender()
        except Exception:
            sender = None
        name = " ".join(x for x in (getattr(sender, "first_name", None), getattr(sender, "last_name", None)) if x)
        db.add_pending(uid, name[:80] or None, getattr(sender, "username", None),
                       getattr(sender, "lang_code", None))
        status = "pending"
    if status == "pending":
        await notify_owner(uid)
    return status


def blocked_card(status: str) -> str:
    if status == "pending":
        return card("⏳ <b>Approval pending</b>\n\nTumhari request save ho gayi hai.\n"
                    "Owner approve karega tab tum hoster use kar paoge.", "ACCESS")
    return card("🚫 <b>Access denied</b>\n\nOwner ne tumhari request reject kar di hai.", "ACCESS")


async def owner_decision(event, uid, act, arg):
    if uid != HOSTER_OWNER:
        return await event.answer("Sirf owner approve/reject kar sakta hai.", alert=True)
    if not (arg and arg.isdigit()):
        return await event.answer("Invalid request.", alert=True)
    target = int(arg)
    new = "approved" if act == "ap" else "rejected"
    changed = db.decide(target, new)
    row = db.user(target)
    if not row:
        return await event.answer("User nahi mila.", alert=True)
    try:
        await event.edit(approval_card(row, row["status"]), buttons=None)
    except MessageNotModifiedError:
        pass
    except Exception:
        pass
    if not changed:
        return await event.answer(f"Pehle se {row['status']} hai.", alert=True)
    await event.answer("Approved ✅" if new == "approved" else "Rejected 🚫")
    try:
        if new == "approved":
            await bot.send_message(target, card("✅ <b>Approved!</b>\n\nOwner ne tumhe approve kar diya. "
                                                "Ab hoster use kar sakte ho.", "ACCESS"),
                                   buttons=[[B("🏠 Open panel", "home")]])
        else:
            await drop_state(target)
            await bot.send_message(target, blocked_card("rejected"))
    except Exception as e:
        print(f"[approval] user notify failed: {type(e).__name__}", flush=True)


# ───────────── host flow ─────────────

def code_hint(sent) -> str:
    """Telegram code kahan bhej raha hai, user ko batao."""
    n = type(getattr(sent, "type", None)).__name__
    if "Sms" in n:
        return "💬 Code <b>SMS</b> se aayega."
    if "Call" in n:
        return "📞 Code <b>call</b> se aayega."
    if "App" in n:
        return ("📱 Code <b>Telegram app ke andar</b> aaya hai, SMS nahi aayega.\n"
                "Us number wale account me official <b>Telegram</b> chat kholo (jahan login hai).")
    return "📩 Code bhej diya gaya hai."


def code_card(sent, resend_unavailable: bool = False) -> str:
    resend_hint = (
        "⚠️ Telegram ke paas abhi SMS/call resend option nahi hai. App check karo ya baad me try karo."
        if resend_unavailable else
        "Code nahi aaya? Resend try karo — SMS/call Telegram ke availability par depend karta hai."
    )
    return card(
        f"{code_hint(sent)}\n\n"
        "Code ko <b>beech me space</b> dekar bhejo, jaise <code>1 2 3 4 5</code>\n"
        "<i>(seedha bhejoge to Telegram code block kar deta hai)</i>\n\n"
        f"{resend_hint}"
    )


CODE_BTNS = [[B("🔁 Resend code", "resend")], [B("❌ Cancel", "cancel")]]

RULES = (
    "Host karne se pehle ek minute:\n\n"
    "• Tumhara session <b>encrypted</b> store hota hai, aur tum kabhi bhi 🗑 Remove se uska "
    "poora data delete kar sakte ho.\n"
    "• Session = account ka access. Sirf apna hi account host karo.\n"
    "• Spam, raid, abuse ya kisi ko pareshan karne ke liye hosting <b>allowed nahi</b> — "
    "aisa mile to account hata diya jayega.\n\n"
    "Aage badhne par tum ye sab maante ho."
)


async def host_begin(uid, st_msg):
    if len(db.accounts(uid)) >= MAX_PER_USER and not is_staff(uid):
        return card(f"❌ Limit full — ek user max <b>{MAX_PER_USER}</b> accounts host kar sakta hai."), [[B("⬅️ Back", "home")]], None
    if len(db.accounts()) >= MAX_TOTAL:
        return card("❌ Hoster abhi full hai, thodi der baad try karo."), [[B("⬅️ Back", "home")]], None
    st = {"step": "owner", "msg": st_msg, "ts": time.time()}
    STATE[uid] = st
    text = card(
        "👑 <b>Step 1/4 · Owner ID</b>\n\n"
        "Is userbot ka <b>Owner ID</b> bhejo (numeric user id).\n"
        "Ye ID userbot ke saare commands chala payegi.\n\n"
        "<i>ID nahi pata? @userinfobot se mil jaati hai.</i>"
    )
    return text, [[B("🙋 Main hi owner hoon", "selfowner")], [B("❌ Cancel", "cancel")]], st


def api_id_card():
    return card(
        "🧩 <b>Step 2/4 · API ID</b>\n\n"
        "Jis account ko connect kar rahe ho, uska <b>API ID</b> bhejo.\n\n"
        "<i>Kaise milega: my.telegram.org → us account ke number se login → "
        "API development tools → app banao → <b>api_id</b> aur <b>api_hash</b> milenge.</i>"
    ), [[B("❌ Cancel", "cancel")]]


def api_hash_card():
    return card(
        "🔏 <b>Step 3/4 · API HASH</b>\n\n"
        "Ab usi app ka <b>API HASH</b> bhejo (32 characters).\n"
        "<i>Message turant delete ho jayega.</i>"
    ), [[B("❌ Cancel", "cancel")]]


def method_card(st):
    return card(
        f"👑 Owner · <code>{st['owner']}</code>\n\n"
        "🔐 <b>Step 4/4 · Login method</b>\n\n"
        "📲 <b>Phone + OTP</b> — number do, code aayega (recommended)\n"
        "🔑 <b>Session string</b> — Telethon string session paste karo"
    ), [
        [B("📲 Phone + OTP", "m_phone"), B("🔑 Session string", "m_string")],
        [B("❌ Cancel", "cancel")],
    ]


async def finish_host(uid, st, session, me):
    """Session valid hai — save karo, start karo, result dikhao."""
    if db.by_tg(me.id):
        await drop_state(uid)
        return await bot.send_message(uid, card("❌ Ye account pehle se hosted hai."),
                                      buttons=[[B("📂 My Accounts", "list")]])
    name = (me.first_name or "User")[:40]
    tag = db.add(uid, st["owner"], me.id, name, session, DEFAULT_PREFIX, st["api_id"], st["api_hash"])
    msg_id = st.get("msg")
    await drop_state(uid)
    st2 = {"msg": msg_id}
    await show(uid, st2, card(f"⚡ <b>{tag}</b> start ho raha hai...\n\n<i>{E(name)} ka userbot boot ho raha hai</i>"), None)
    lp = runner.log_path(tag)
    since = os.path.getsize(lp) if os.path.exists(lp) else 0
    await runner.start(tag)
    res = await runner.wait_ready(tag, since)
    row = db.get(tag)
    if res == "READY":
        text, btn = acc_card(row)
        text = text.replace("╭ ⋆.☆ ─────────────\n\n", "╭ ⋆.☆ ─────────────\n\n✅ <b>Hosted successfully!</b>\n"
                            f"Ab apne account se <code>{E(row['prefix'])}menu</code> bhejo.\n\n", 1)
        await show(uid, st2, text, btn)
    else:
        why = {"INVALID": "Session invalid/expired lag raha hai.", "DEAD": "Process start hote hi band ho gaya.",
               "TIMEOUT": "Boot hone me der lag rahi hai."}[res]
        text, btn = acc_card(row)
        await show(uid, st2, card(f"⚠️ {why}\n📜 Logs me check karo.") + "\n\n" + text, btn)


async def handle_input(event, st):
    uid = event.sender_id
    text = (event.raw_text or "").strip()
    step = st["step"]
    st["ts"] = time.time()

    async def wipe():
        try:
            await event.delete()
        except Exception:
            pass

    if step == "owner":
        await wipe()
        if not re.fullmatch(r"\d{5,15}", text):
            return await show(uid, st, card("❌ Valid numeric ID bhejo (sirf digits).\n\n👑 Owner ID?"),
                              [[B("🙋 Main hi owner hoon", "selfowner")], [B("❌ Cancel", "cancel")]])
        st["owner"] = int(text)
        st["step"] = "api_id"
        t, b = api_id_card()
        return await show(uid, st, t, b)

    if step == "api_id":
        await wipe()
        if not re.fullmatch(r"\d{4,12}", text):
            return await show(uid, st, card("❌ API ID sirf digits me hota hai. Dobara bhejo."),
                              [[B("❌ Cancel", "cancel")]])
        st["api_id"] = int(text)
        st["step"] = "api_hash"
        t, b = api_hash_card()
        return await show(uid, st, t, b)

    if step == "api_hash":
        await wipe()
        if not re.fullmatch(r"[0-9a-fA-F]{32}", text):
            return await show(uid, st, card("❌ API HASH 32 characters ka hota hai (0-9, a-f). Dobara bhejo."),
                              [[B("❌ Cancel", "cancel")]])
        st["api_hash"] = text.lower()
        st["step"] = "method"
        t, b = method_card(st)
        return await show(uid, st, t, b)

    if step == "string":
        await wipe()
        await show(uid, st, card("⚡ Session check ho raha hai..."), None)
        cli = TelegramClient(StringSession(text), st["api_id"], st["api_hash"])
        try:
            await cli.connect()
            if not await cli.is_user_authorized():
                raise ValueError("unauthorized")
            me = await cli.get_me()
        except Exception:
            try:
                await cli.disconnect()
            except Exception:
                pass
            return await show(uid, st, card("❌ Session valid nahi hai, ya API ID/HASH galat hai.\n"
                                            "Dobara session bhejo ya Cancel karo."),
                              [[B("❌ Cancel", "cancel")]])
        await cli.disconnect()
        return await finish_host(uid, st, text, me)

    if step == "phone":
        await wipe()
        phone = re.sub(r"[^\d+]", "", text)
        if not re.fullmatch(r"\+\d{8,15}", phone):
            return await show(uid, st, card("❌ Number country code ke saath bhejo, jaise <code>+919876543210</code>"),
                              [[B("❌ Cancel", "cancel")]])
        await show(uid, st, card("⚡ OTP bheja ja raha hai..."), None)
        cli = TelegramClient(StringSession(), st["api_id"], st["api_hash"])
        try:
            await asyncio.wait_for(cli.connect(), 30)
            sent = await asyncio.wait_for(cli.send_code_request(phone), 30)
            print(f"[otp] {phone[:4]}*** -> {type(sent.type).__name__}", flush=True)
        except asyncio.TimeoutError:
            print("[otp] TIMEOUT: Telegram se reply nahi aaya", flush=True)
            try:
                await cli.disconnect()
            except Exception:
                pass
            return await show(uid, st, card("⏳ Telegram se 30s me reply nahi aaya.\n"
                                            "Server ka internet / IP check karo, ya thodi der baad try karo."),
                              [[B("❌ Cancel", "cancel")]])
        except PhoneNumberInvalidError:
            await cli.disconnect()
            return await show(uid, st, card("❌ Number invalid hai."), [[B("❌ Cancel", "cancel")]])
        except PhoneNumberBannedError:
            await cli.disconnect()
            return await show(uid, st, card("🚫 Ye number Telegram par banned hai."), [[B("❌ Cancel", "cancel")]])
        except PhoneNumberFloodError:
            await cli.disconnect()
            return await show(uid, st, card("⏳ Is number par bahut zyada code request ho chuki hain.\n"
                                            "Telegram kuch ghante (kabhi 24h) tak code nahi bhejta. Tab tak "
                                            "🔑 <b>Session string</b> method use karo."), [[B("❌ Cancel", "cancel")]])
        except ApiIdInvalidError:
            await cli.disconnect()
            st["step"] = "api_id"
            t, b = api_id_card()
            return await show(uid, st, card("❌ Ye API ID/HASH galat hai. Dobara try karo.") + "\n\n" + t, b)
        except FloodWaitError as fw:
            await cli.disconnect()
            return await show(uid, st, card(f"⏳ Telegram ne roka hai — {fw.seconds}s baad try karo."),
                              [[B("❌ Cancel", "cancel")]])
        except Exception as e:
            print(f"[otp] ERROR {type(e).__name__}: {e}", flush=True)
            await cli.disconnect()
            return await show(uid, st, card(f"❌ OTP nahi gaya → <code>{E(type(e).__name__)}</code>\n{E(str(e)[:80])}"),
                              [[B("❌ Cancel", "cancel")]])
        st.update(client=cli, phone=phone, hash=sent.phone_code_hash, sent=sent, step="code")
        return await show(uid, st, code_card(sent), CODE_BTNS)

    if step == "code":
        await wipe()
        digits = re.sub(r"\D", "", text)
        cli = st["client"]
        try:
            await cli.sign_in(phone=st["phone"], code=digits, phone_code_hash=st["hash"])
        except SessionPasswordNeededError:
            st["step"] = "password"
            return await show(uid, st, card("🔐 2-step password laga hai. Wo bhejo."), [[B("❌ Cancel", "cancel")]])
        except PhoneCodeInvalidError:
            return await show(uid, st, card("❌ Code galat hai, dobara bhejo (<code>1 2 3 4 5</code>)."),
                              [[B("❌ Cancel", "cancel")]])
        except PhoneCodeExpiredError:
            await drop_state(uid)
            return await show(uid, {"msg": st.get("msg")}, card("⌛ Code expire ho gaya. Dobara host karo."),
                              [[B("➕ Host Userbot", "host")]])
        except Exception as e:
            return await show(uid, st, card(f"❌ Login fail → {E(str(e)[:60])}"), [[B("❌ Cancel", "cancel")]])
        me = await cli.get_me()
        session = cli.session.save()
        await cli.disconnect()
        st["client"] = None
        return await finish_host(uid, st, session, me)

    if step == "password":
        await wipe()
        cli = st["client"]
        try:
            await cli.sign_in(password=text)
        except PasswordHashInvalidError:
            return await show(uid, st, card("❌ Password galat hai, dobara bhejo."), [[B("❌ Cancel", "cancel")]])
        except Exception as e:
            return await show(uid, st, card(f"❌ Login fail → {E(str(e)[:60])}"), [[B("❌ Cancel", "cancel")]])
        me = await cli.get_me()
        session = cli.session.save()
        await cli.disconnect()
        st["client"] = None
        return await finish_host(uid, st, session, me)

    if step in ("setprefix", "setowner"):
        await wipe()
        tag = st["tag"]
        row = db.get(tag)
        if not can_manage(uid, row):
            return await drop_state(uid)
        if step == "setprefix":
            if len(text) != 1 or text.isalnum() or text.isspace() or text == "/":
                return await show(uid, st, card("❌ Prefix 1 symbol hona chahiye, jaise <code>~</code> <code>.</code> <code>!</code>"),
                                  [[B("❌ Cancel", f"set:{tag}")]])
            db.set(tag, "prefix", text)
        else:
            if not re.fullmatch(r"\d{5,15}", text):
                return await show(uid, st, card("❌ Valid numeric ID bhejo."), [[B("❌ Cancel", f"set:{tag}")]])
            db.set(tag, "owner_id", int(text))
        was = runner.running(tag)
        msg = st.get("msg")
        await drop_state(uid)
        if was:
            await runner.restart(tag)
        t, b = acc_card(db.get(tag))
        return await show(uid, {"msg": msg}, t, b)


# ───────────── commands ─────────────
@bot.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
async def on_message(event):
    uid = event.sender_id
    if db.is_banned(uid):
        return
    state = await gate(uid, event.get_sender)
    if state != "ok":
        if time.time() - _deny_ts.get(uid, 0) > 30:
            _deny_ts[uid] = time.time()
            await event.respond(blocked_card(state))
        return
    text = (event.raw_text or "").strip()

    if text.startswith("/"):
        cmd, _, arg = text[1:].partition(" ")
        cmd = cmd.split("@")[0].lower()
        arg = arg.strip()
        await drop_state(uid)
        return await handle_command(event, uid, cmd, arg)

    st = STATE.get(uid)
    if st:
        try:
            await handle_input(event, st)
        except Exception as e:
            print("input error:", repr(e), flush=True)
            await drop_state(uid)
            await bot.send_message(uid, card("❌ Kuch gadbad ho gayi, dobara try karo."),
                                   buttons=home_buttons(uid))


async def handle_command(event, uid, cmd, arg):
    if cmd in ("start", "panel", "menu"):
        t, b = home_card(uid)
        return await event.respond(t, buttons=b)
    if cmd in ("host", "pair"):
        return await event.respond(RULES_CARD(), buttons=[[B("✅ Agree & continue", "host_ok")],
                                                          [B("⬅️ Back", "home")]])
    if cmd in ("accounts", "list"):
        t, b = list_view(uid)
        return await event.respond(t, buttons=b)
    if cmd == "status":
        t, b = health_view()
        return await event.respond(t, buttons=b)
    if cmd == "help":
        t, b = help_view()
        return await event.respond(t, buttons=b)

    if not is_staff(uid):
        return
    if cmd == "audit":
        rows = db.accounts()
        lines = [f"{status_icon(r['tag'])} <code>{r['tag']}</code> · {E(r['name'])} · host <code>{r['host_uid']}</code> · owner <code>{r['owner_id']}</code>"
                 for r in rows] or ["(koi account nahi)"]
        return await event.respond(card("\n".join(lines), "AUDIT"))
    if cmd == "backup":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(os.path.join(DATA, "hoster.db"), "hoster.db")
        buf.seek(0)
        buf.name = f"lofi_backup_{int(time.time())}.zip"
        return await bot.send_file(uid, buf, caption=card("📦 DB backup (sessions encrypted hain, key alag rakho)", "BACKUP"))
    if uid != HOSTER_OWNER:
        return
    if cmd in ("addsudo", "delsudo", "ban", "unban") and not re.fullmatch(r"\d+", arg):
        return await event.respond(card(f"❌ Usage → <code>/{cmd} &lt;user_id&gt;</code>"))
    if cmd == "addsudo":
        db.q("INSERT OR IGNORE INTO sudo VALUES(?)", int(arg))
        return await event.respond(card(f"✅ Sudo added → <code>{arg}</code>"))
    if cmd == "delsudo":
        db.q("DELETE FROM sudo WHERE uid=?", int(arg))
        return await event.respond(card(f"✅ Sudo removed → <code>{arg}</code>"))
    if cmd == "ban":
        db.q("INSERT OR IGNORE INTO banned VALUES(?)", int(arg))
        for r in db.accounts(int(arg)):
            await runner.stop(r["tag"])
        return await event.respond(card(f"🚫 Banned → <code>{arg}</code> (unke accounts stop kar diye)"))
    if cmd == "unban":
        db.q("DELETE FROM banned WHERE uid=?", int(arg))
        return await event.respond(card(f"✅ Unbanned → <code>{arg}</code>"))


def RULES_CARD():
    return card(RULES, "HOST · RULES")


# ───────────── views ─────────────
def list_view(uid):
    rows = db.accounts(uid)
    btn = [[B(f"{status_icon(r['tag'])} {r['tag']} · {r['name']}", f"acc:{r['tag']}")] for r in rows]
    btn.append([B("➕ Host new", "host"), B("⬅️ Back", "home")])
    body = "Apna account chuno:" if rows else "Abhi koi account host nahi hai.\n<b>➕ Host new</b> dabao."
    return card(body, "ACCOUNTS"), btn


def health_view():
    rows = db.accounts()
    run = sum(1 for r in rows if runner.running(r["tag"]))
    lines = [
        f"⏱ Hoster uptime · <b>{fmt_dur(time.time() - BOOT)}</b>",
        f"📦 Hosted · <b>{len(rows)}</b> / {MAX_TOTAL}",
        f"🟢 Running · <b>{run}</b>   🔴 Stopped · <b>{len(rows) - run}</b>",
    ]
    if psutil:
        vm = psutil.virtual_memory()
        lines.append(f"🧠 RAM · <b>{vm.percent:.0f}%</b>   ⚙️ CPU · <b>{psutil.cpu_percent(interval=None):.0f}%</b>")
    return card("\n".join(lines), "HEALTH"), [[B("🔄 Refresh", "health"), B("⬅️ Back", "home")]]


def help_view():
    body = (
        "<b>Host kaise kare?</b>\n"
        "1️⃣ ➕ Host Userbot dabao\n"
        "2️⃣ Owner ID do\n"
        "3️⃣ Phone+OTP ya session string se login karo\n"
        "4️⃣ Userbot start — account se <code>~menu</code> bhejo\n\n"
        "<b>Commands</b>\n"
        "/panel · /accounts · /status · /host · /help\n"
        "<i>Staff:</i> /audit · /backup · /addsudo · /delsudo · /ban · /unban"
    )
    return card(body, "HELP"), [[B("⬅️ Back", "home")]]


# ───────────── callbacks ─────────────
@bot.on(events.CallbackQuery)
async def on_cb(event):
    uid = event.sender_id
    if db.is_banned(uid):
        return await event.answer("Banned.", alert=True)
    data = event.data.decode()
    parts = data.split(":")
    act, arg = parts[0], (parts[1] if len(parts) > 1 else None)

    async def edit(text, buttons):
        try:
            await event.edit(text, buttons=buttons)
        except MessageNotModifiedError:
            pass

    try:
        if act in ("ap", "rj"):
            return await owner_decision(event, uid, act, arg)

        state = await gate(uid, event.get_sender)
        if state != "ok":
            return await event.answer("⏳ Approval pending — owner ke approve karne ka wait karo."
                                      if state == "pending" else "🚫 Access denied.", alert=True)

        if act == "home":
            await drop_state(uid)
            t, b = home_card(uid)
            return await edit(t, b)

        if act == "cancel":
            await drop_state(uid)
            t, b = home_card(uid)
            return await edit(t, b)

        if act == "help":
            t, b = help_view()
            return await edit(t, b)

        if act == "health":
            t, b = health_view()
            await edit(t, b)
            return await event.answer("Refreshed")

        if act == "list":
            await drop_state(uid)
            t, b = list_view(uid)
            return await edit(t, b)

        if act == "host":
            return await edit(RULES_CARD(), [[B("✅ Agree & continue", "host_ok")], [B("⬅️ Back", "home")]])

        if act == "host_ok":
            await drop_state(uid)
            t, b, st = await host_begin(uid, event.message_id)
            return await edit(t, b)

        if act == "selfowner":
            st = STATE.get(uid)
            if not st:
                return await event.answer("Session expire, dobara host karo", alert=True)
            st["owner"] = uid
            st["step"] = "api_id"
            t, b = api_id_card()
            return await edit(t, b)

        if act == "resend":
            st = STATE.get(uid)
            if not st or st.get("step") != "code":
                return await event.answer("Session expire, dobara host karo", alert=True)
            cli = st["client"]
            try:
                try:
                    sent = await cli(functions.auth.ResendCodeRequest(st["phone"], st["hash"]))
                except PhoneCodeExpiredError:
                    # purana code expire ho gaya — naya code request karo
                    sent = await cli.send_code_request(st["phone"])
                st["hash"] = sent.phone_code_hash
            except FloodWaitError as fw:
                return await event.answer(f"{fw.seconds}s baad try karo", alert=True)
            except PhoneNumberFloodError:
                return await event.answer("Is number par bahut requests ho gayi, kuch ghante ruko", alert=True)
            except SendCodeUnavailableError:
                await edit(code_card(st["sent"], resend_unavailable=True),
                           [[B("❌ Cancel", "cancel")]])
                return await event.answer(
                    "Telegram ne abhi SMS/call resend option nahi diya. Telegram app me code check karo.",
                    alert=True,
                )
            except Exception as e:
                print(f"[otp] resend ERROR {type(e).__name__}: {e}", flush=True)
                return await event.answer(f"Resend nahi ho paya: {type(e).__name__}", alert=True)
            st["sent"] = sent
            print(f"[otp] resend -> {type(sent.type).__name__}", flush=True)
            await event.answer("Naya code bheja")
            return await edit(code_card(sent), CODE_BTNS)

        if act in ("m_phone", "m_string"):
            st = STATE.get(uid)
            if not st or "api_hash" not in st:
                return await event.answer("Session expire, dobara host karo", alert=True)
            if act == "m_phone":
                st["step"] = "phone"
                return await edit(card("📲 <b>Phone login</b>\n\nApna number country code ke saath bhejo.\n"
                                       "Jaise <code>+919876543210</code>"), [[B("❌ Cancel", "cancel")]])
            st["step"] = "string"
            return await edit(card("🔑 <b>Session string</b>\n\nApni Telethon string session bhejo.\n"
                                   "<i>Message turant delete ho jayega.</i>"), [[B("❌ Cancel", "cancel")]])

        # ----- account-specific -----
        row = db.get(arg) if arg else None
        if act in {"acc", "start", "stop", "restart", "logs", "set", "setprefix", "setowner", "rm", "rmy"}:
            if not can_manage(uid, row):
                return await event.answer("Ye account tumhara nahi hai.", alert=True)
            tag = row["tag"]

            if act == "acc":
                t, b = acc_card(row)
                return await edit(t, b)

            if act == "start":
                if runner.running(tag):
                    return await event.answer("Pehle se running hai 🟢")
                await event.answer("Starting...")
                await edit(card(f"⚡ <b>{tag}</b> start ho raha hai..."), None)
                lp = runner.log_path(tag)
                since = os.path.getsize(lp) if os.path.exists(lp) else 0
                await runner.start(tag)
                res = await runner.wait_ready(tag, since)
                t, b = acc_card(db.get(tag))
                if res != "READY":
                    t = card(f"⚠️ Start issue: <b>{res}</b> — 📜 Logs dekho.") + "\n\n" + t
                return await edit(t, b)

            if act == "stop":
                if not runner.running(tag):
                    return await event.answer("Pehle se stopped hai 🔴")
                await runner.stop(tag)
                await event.answer("Stopped")
                t, b = acc_card(db.get(tag))
                return await edit(t, b)

            if act == "restart":
                await event.answer("Restarting...")
                await edit(card(f"🔁 <b>{tag}</b> restart ho raha hai..."), None)
                lp = runner.log_path(tag)
                since = os.path.getsize(lp) if os.path.exists(lp) else 0
                await runner.restart(tag)
                res = await runner.wait_ready(tag, since)
                t, b = acc_card(db.get(tag))
                if res != "READY":
                    t = card(f"⚠️ Restart issue: <b>{res}</b> — 📜 Logs dekho.") + "\n\n" + t
                return await edit(t, b)

            if act == "logs":
                tail = runner.tail(tag) or "(abhi koi log nahi)"
                await edit(card(f"<pre>{E(tail[-3000:])}</pre>", f"{tag} · LOGS"),
                           [[B("🔄 Refresh", f"logs:{tag}"), B("⬅️ Back", f"acc:{tag}")]])
                return await event.answer("Refreshed")

            if act == "set":
                await drop_state(uid)
                return await edit(card(
                    f"🔑 Prefix · <code>{E(row['prefix'])}</code>\n👑 Owner · <code>{row['owner_id']}</code>",
                    f"{tag} · SETTINGS"),
                    [[B("🔑 Change prefix", f"setprefix:{tag}"), B("👑 Change owner", f"setowner:{tag}")],
                     [B("⬅️ Back", f"acc:{tag}")]])

            if act in ("setprefix", "setowner"):
                await drop_state(uid)
                STATE[uid] = {"step": act, "tag": tag, "msg": event.message_id, "ts": time.time()}
                ask = ("Naya <b>prefix</b> bhejo (1 symbol, jaise <code>~</code> <code>.</code> <code>!</code>)"
                       if act == "setprefix" else "Naya <b>Owner ID</b> bhejo (numeric).")
                return await edit(card(ask), [[B("❌ Cancel", f"set:{tag}")]])

            if act == "rm":
                return await edit(card(f"⚠️ <b>{tag}</b> ({E(row['name'])}) delete karna hai?\n"
                                       "Session aur saara data hat jayega."),
                                  [[B("✅ Haan, delete", f"rmy:{tag}"), B("❌ Cancel", f"acc:{tag}")]])

            if act == "rmy":
                await runner.stop(tag, remember=False)
                db.delete(tag)
                import shutil
                shutil.rmtree(os.path.join(ACC_DIR, tag), ignore_errors=True)
                await event.answer("Deleted 🗑")
                t, b = list_view(uid)
                return await edit(t, b)

        # ----- staff -----
        if act in ("admin", "all", "backup") and not is_staff(uid):
            return await event.answer("Staff only", alert=True)

        if act == "admin":
            rows = db.accounts()
            run = sum(1 for r in rows if runner.running(r["tag"]))
            return await edit(card(f"👥 Accounts · <b>{len(rows)}</b>\n🟢 Running · <b>{run}</b>\n"
                                   f"🛡 Sudo · <b>{len(db.q('SELECT uid FROM sudo').fetchall())}</b>", "ADMIN"),
                              [[B("👥 All accounts", "all"), B("💠 Health", "health")],
                               [B("⬅️ Back", "home")]])

        if act == "all":
            rows = db.accounts()
            btn = [[B(f"{status_icon(r['tag'])} {r['tag']} · {r['name']}", f"acc:{r['tag']}")] for r in rows]
            btn.append([B("⬅️ Back", "admin")])
            return await edit(card("Saare hosted accounts:", "ALL ACCOUNTS"), btn)

        await event.answer()
    except Exception as e:
        print("callback error:", repr(e), flush=True)
        try:
            await event.answer("Kuch gadbad hui, dobara try karo", alert=True)
        except Exception:
            pass


# ───────────── background tasks ─────────────
async def watchdog():
    while True:
        await asyncio.sleep(8)
        for tag, proc in list(runner.procs.items()):
            if proc.returncode is None:
                continue
            runner.procs.pop(tag, None)
            runner.started.pop(tag, None)
            row = db.get(tag)
            if not row:
                continue
            if proc.returncode == 3:
                db.set(tag, "autostart", 0)
                await notify(row["host_uid"], f"⚠️ <b>{tag}</b> ka session invalid/expire ho gaya.\n"
                                              "Account remove karke dobara host karo.")
                continue
            hist = [t for t in runner.crashes.get(tag, []) if time.time() - t < 600] + [time.time()]
            runner.crashes[tag] = hist
            if len(hist) > 5:
                db.set(tag, "autostart", 0)
                await notify(row["host_uid"], f"🔴 <b>{tag}</b> baar-baar crash ho raha tha, isliye stop kar diya.\n"
                                              "📜 Logs dekho, phir ▶️ Start karo.")
            else:
                await asyncio.sleep(2)
                await runner.start(tag)


async def state_cleaner():
    while True:
        await asyncio.sleep(60)
        for uid, st in list(STATE.items()):
            if time.time() - st.get("ts", 0) > 600:
                await drop_state(uid)
                try:
                    await bot.send_message(uid, card("⌛ Time out ho gaya. Dobara shuru karo."),
                                           buttons=home_buttons(uid))
                except Exception:
                    pass


async def main():
    await bot.start(bot_token=BOT_TOKEN)
    me = await bot.get_me()
    print(f"LOFI GWD hoster up · @{me.username}", flush=True)

    for r in db.accounts():
        if r["autostart"]:
            await runner.start(r["tag"])
            await asyncio.sleep(1.5)  # stagger, flood se bachne ke liye

    for r in db.pending_unnotified():
        await notify_owner(r["uid"])
    asyncio.create_task(watchdog())
    asyncio.create_task(state_cleaner())
    try:
        await bot.run_until_disconnected()
    finally:
        for tag in list(runner.procs):
            await runner.stop(tag, remember=False)


if __name__ == "__main__":
    asyncio.run(main())
