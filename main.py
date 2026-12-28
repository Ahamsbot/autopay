"""
Telegram Shop Bot  |  aiogram 3  |  MinorUPI (API polling, NO webhook) + Manual UTR payments
Single file, no .env.

Install :  pip install -U aiogram aiohttp qrcode pillow
Run     :  python main.py
Setup   :  1) BOT_TOKEN and OWNER_IDS neeche bharo
           2) bot me "🛠 Admin Panel" -> payment settings -> mode / keys set karo
"""
from keep_alive import keep_alive
keep_alive()
import asyncio
import base64
import datetime
import difflib
import gzip
import html
import io
import json
import logging
import math
import re
import sqlite3
import tempfile
import time
import uuid
import os
from urllib.parse import quote

import aiohttp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand, BotCommandScopeChat, BufferedInputFile, CallbackQuery, FSInputFile, ChatAdministratorRights, ChatJoinRequest, ChatMemberUpdated, InlineKeyboardButton,
    InlineKeyboardMarkup, KeyboardButton, KeyboardButtonRequestChat, LabeledPrice, Message, PreCheckoutQuery, ReplyKeyboardMarkup,
)

# poora bot Indian time (IST) me chale (Linux / Render par)
os.environ["TZ"] = "Asia/Kolkata"
try:
    time.tzset()
except AttributeError:          # windows par tzset nahi hota (ist() helper phir bhi sahi time dega)
    pass

# ============================ CONFIG ============================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
OWNER_IDS = [8427715477,7406941871]          # owner(s): sab permission + admins add/edit/remove sirf inhe
DB_PATH = "bot.db"
MONGO_URL = os.environ.get("MONGO_URL", "").strip().strip("\"'")   # MongoDB Atlas link: poora data yahin permanent save hota hai
CLOUD_SYNC_SEC = 60              # purchase / payment / wallet / product / setting badle to itne sec me save
CLOUD_SLOW_SEC = 900             # baaki chhote badlaav (naye user, message ids) har 15 min me
AUTO_BACKUP_HOURS = 6            # backup channel set NA ho to owners ko har itne ghante me backup file milegi (0 = band)
BACKUP_CHANNEL_HOURS = 24        # backup channel set ho to har itne ghante me backup channel me upload hogi
CARD_KEEP_HOURS = 24             # approved/rejected admin cards itne ghante baad delete
MANUAL_PAGE_TTL = 3600           # manual payment QR page itne seconds baad delete
MENU_TTL_MIN = 30                # menu / button messages itne minute (last use ke baad) me auto delete
ORDER_EXPIRY_MIN = 10            # UPI order expiry (minutes)
POLL_EVERY = 5                   # payment status check interval (seconds)
INVITE_TTL = 86400               # private-group invite link validity (seconds)
DIRECT_TTL = 2400                # my purchases ke seedhe (no join-request) links ki validity (40 min)
DIRECT_REUSE = 900               # itni der tak (15 min) wahi link dobara dikhao, naya na banao

DEFAULTS = {
    "base_url": "https://minorupi.onrender.com",
    "api_key": "",
    "status_path": "/api/v1/orders/{order_id}",   # order status endpoint (admin se change ho sakta hai)
    "pay_mode": "auto",                            # auto = MinorUPI API | manual = UTR + screenshot
    "manual_upi": "",                              # manual mode: apni UPI ID
    "manual_name": "",                             # manual mode: payee name
    "manual_qr": "",                               # manual mode: uploaded QR image (file_id)
    "manual_upi2": "",                             # 2nd upi (shown only after "qr not working")
    "manual_name2": "",
    "manual_qr2": "",
    "manual_desc": "",                             # manual mode: custom description shown under the QR
    "auto_utr": "1",                               # screenshot -> auto detect UTR (1 = on)
    "age_on": "1",                                 # 18+ disclaimer: 1 = on, 0 = off
    "ocr_key": "",                                 # ocr.space API key (free: https://ocr.space/ocrapi/freekey)
    "gemini_key": "",                              # optional: Google Gemini API key (free: https://aistudio.google.com/apikey) - utr detect ko aur pakka karta hai
    "utr_help": "1",                               # "What is UTR / Transaction ID?" button (1 = on)
    "utr_help_text": "",                           # custom help text / link (empty = default text)
    "log_manual": "",                              # log channel id for MANUAL payments
    "log_auto": "",                                # log channel id for AUTO (api) payments
    "log_stars": "",                               # log channel id for STARS payments
    "backup_channel": "",                          # backup channel id (24 hr backup yahin upload hoga)
    "stars_on": "1",                               # telegram stars payment option (1 = on)
    "support_link": "",
    "proof_link": "",                              # "Proof Dekho" button ka link (channel / post)
    "qr_support": "1",                             # support button under payment page (1 = on)
    "protect": "1",                                # no save / no forward for delivered content (1 = on)
    "referral_bonus": "5",                         # refer & earn: har friend par Rs 5
    "preview_ttl": "300",                          # preview 5 min (300 sec) baad delete
    "proof_channel": "",                           # proof channel id: approve hone par purchase proof yahan auto post hota hai
    "proof_auto": "1",                             # approve card par "auto post in proof channel" ka default (1 = on)
    "react_emojis": "👍 🔥 ❤️",                      # product page ke 3 reaction emoji (max 3, space se alag)
}
# ================================================================

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("shopbot")
bot: Bot = None  # type: ignore

# ------------------------- small caps -------------------------
_SC = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))
# code / pre / link labels / tags / urls stay untouched
_KEEP = re.compile(r"(<code>.*?</code>|<pre>.*?</pre>|<a\s[^>]*>.*?</a>|<[^>]+>|https?://\S+|upi://\S+|&\w+;)", re.S)


def sc(text) -> str:
    out = []
    for part in _KEEP.split(str(text)):
        if not part:
            continue
        out.append(part if _KEEP.fullmatch(part) else "".join(_SC.get(ch.lower(), ch) for ch in part))
    return "".join(out)


def esc(s) -> str:
    return html.escape(str(s))


def inr(x) -> str:
    return "₹" + f"{float(x):.2f}".rstrip("0").rstrip(".")


# ---------------------------- database ----------------------------
db = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
db.row_factory = sqlite3.Row
for _p in ("journal_mode=WAL", "synchronous=NORMAL", "temp_store=MEMORY", "cache_size=-16000"):
    try:
        db.execute("PRAGMA " + _p)
    except sqlite3.Error:
        pass


def ex(sql, args=()):
    return db.execute(sql, args)


def q(sql, args=(), one=False):
    rows = db.execute(sql, args).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def init_db():
    ex("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, username TEXT,
          balance REAL DEFAULT 0, referred_by INTEGER, refs INTEGER DEFAULT 0, joined INTEGER)""")
    ex("""CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, price REAL,
          stars INTEGER DEFAULT 0, description TEXT DEFAULT '', active INTEGER DEFAULT 1,
          mrp REAL DEFAULT 0, group_id INTEGER DEFAULT 0)""")
    for col, ddl in (("mrp", "REAL DEFAULT 0"), ("group_id", "INTEGER DEFAULT 0"),
                     ("group_desc", "TEXT DEFAULT ''"), ("group_btns", "TEXT DEFAULT ''"),
                     ("sort", "INTEGER DEFAULT 0")):   # upgrade old db
        try:
            ex(f"ALTER TABLE products ADD COLUMN {col} {ddl}")
        except sqlite3.OperationalError:
            pass
    ex("UPDATE products SET sort=id WHERE sort IS NULL OR sort=0")          # keep old order for existing products
    ex("""CREATE TABLE IF NOT EXISTS media(id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER,
          role TEXT, kind TEXT, data TEXT, caption TEXT DEFAULT '')""")
    ex("""CREATE TABLE IF NOT EXISTS purchases(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
          product_id INTEGER, price REAL, method TEXT, ref TEXT UNIQUE, ts INTEGER)""")
    ex("""CREATE TABLE IF NOT EXISTS coupons(id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE,
          percent INTEGER, max_uses INTEGER DEFAULT 0, used INTEGER DEFAULT 0, active INTEGER DEFAULT 1)""")
    ex("""CREATE TABLE IF NOT EXISTS payments(order_id TEXT PRIMARY KEY, user_id INTEGER, kind TEXT,
          product_id INTEGER, coupon_id INTEGER, amount REAL, status TEXT, chat_id INTEGER,
          msg_id INTEGER, expires REAL)""")
    ex("""CREATE TABLE IF NOT EXISTS manual_payments(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
          kind TEXT, product_id INTEGER, coupon_id INTEGER, amount REAL, utr TEXT, photo TEXT,
          status TEXT, chat_id INTEGER, ts INTEGER, reviewer INTEGER)""")
    for col, ddl in (("log_chat", "INTEGER"), ("log_msg", "INTEGER"), ("via", "TEXT DEFAULT 'typed'"),
                     ("slot", "INTEGER DEFAULT 1"), ("shot_sent", "INTEGER DEFAULT 0"),
                     ("proof_post", "INTEGER"), ("proof_done", "INTEGER DEFAULT 0")):
        try:
            ex(f"ALTER TABLE manual_payments ADD COLUMN {col} {ddl}")      # upgrade old db
        except sqlite3.OperationalError:
            pass
    ex("CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, name TEXT, perms TEXT, added INTEGER)")
    ex("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT)")
    ex("CREATE TABLE IF NOT EXISTS age_gate(user_id INTEGER PRIMARY KEY, ok INTEGER DEFAULT 0, arg TEXT DEFAULT '')")
    ex("CREATE TABLE IF NOT EXISTS del_queue(chat_id INTEGER, message_id INTEGER, at REAL)")
    ex("""CREATE TABLE IF NOT EXISTS stars_payments(charge_id TEXT PRIMARY KEY, user_id INTEGER,
          product_id INTEGER, coupon_id INTEGER, stars INTEGER, price REAL, ts INTEGER)""")
    ex("""CREATE TABLE IF NOT EXISTS admin_replies(id INTEGER PRIMARY KEY AUTOINCREMENT, mp_id INTEGER,
          user_id INTEGER, admin_id INTEGER, kind TEXT, text TEXT, file_id TEXT, shot INTEGER DEFAULT 0,
          delivered INTEGER DEFAULT 1, ts INTEGER)""")
    ex("CREATE INDEX IF NOT EXISTS i_adm_rep_mp ON admin_replies(mp_id)")
    # ---- kick user / coupons v2 / wallet credits / feedback (new) ----
    ex("""CREATE TABLE IF NOT EXISTS kicked_access(user_id INTEGER, product_id INTEGER, kicked_at INTEGER,
          reason TEXT DEFAULT '', admin_id INTEGER, PRIMARY KEY(user_id, product_id))""")
    for col, ddl in (("flat", "REAL DEFAULT 0"), ("expires_at", "INTEGER DEFAULT 0"),
                     ("created_at", "INTEGER DEFAULT 0")):
        try:
            ex(f"ALTER TABLE coupons ADD COLUMN {col} {ddl}")             # upgrade old db
        except sqlite3.OperationalError:
            pass
    ex("""CREATE TABLE IF NOT EXISTS coupon_claims(coupon_id INTEGER, user_id INTEGER, ts INTEGER,
          redeemed INTEGER DEFAULT 0, PRIMARY KEY(coupon_id, user_id))""")
    ex("""CREATE TABLE IF NOT EXISTS wallet_credits(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
          admin_id INTEGER, amount REAL, ts INTEGER)""")
    ex("""CREATE TABLE IF NOT EXISTS feedback_pending(purchase_id INTEGER PRIMARY KEY, user_id INTEGER,
          product_id INTEGER, chat_id INTEGER, message_id INTEGER, due_at INTEGER, done INTEGER DEFAULT 0)""")
    ex("CREATE INDEX IF NOT EXISTS i_fb_due ON feedback_pending(done, due_at)")
    ex("""CREATE TABLE IF NOT EXISTS prod_reacts(product_id INTEGER, user_id INTEGER, idx INTEGER,
          PRIMARY KEY(product_id, user_id))""")
    ex("CREATE TABLE IF NOT EXISTS mp_cards(chat_id INTEGER, message_id INTEGER, mp_id INTEGER, "
       "PRIMARY KEY(chat_id, message_id))")
    ex("CREATE TABLE IF NOT EXISTS ui_msgs(chat_id INTEGER, message_id INTEGER, exp REAL, "
       "PRIMARY KEY(chat_id, message_id))")
    ex("""CREATE TABLE IF NOT EXISTS direct_links(link TEXT PRIMARY KEY, user_id INTEGER, product_id INTEGER,
          chat_id INTEGER, used INTEGER DEFAULT 0, ts INTEGER)""")
    ex("""CREATE TABLE IF NOT EXISTS invites(link TEXT PRIMARY KEY, user_id INTEGER, product_id INTEGER,
          chat_id INTEGER, used INTEGER DEFAULT 0, ts INTEGER)""")
    for idx in ("CREATE INDEX IF NOT EXISTS i_pur_user ON purchases(user_id, product_id)",
                "CREATE INDEX IF NOT EXISTS i_pur_ts ON purchases(ts)",
                "CREATE INDEX IF NOT EXISTS i_mp_status ON manual_payments(status, utr)",
                "CREATE INDEX IF NOT EXISTS i_mp_ts ON manual_payments(ts)",
                "CREATE INDEX IF NOT EXISTS i_pay_status ON payments(status)",
                "CREATE INDEX IF NOT EXISTS i_media_prod ON media(product_id, role)",
                "CREATE INDEX IF NOT EXISTS i_cards_mp ON mp_cards(mp_id)",
                "CREATE INDEX IF NOT EXISTS i_del_at ON del_queue(at)",
                "CREATE INDEX IF NOT EXISTS i_ui_exp ON ui_msgs(exp)",
                "CREATE INDEX IF NOT EXISTS i_inv_user ON invites(user_id, product_id)",
                "CREATE INDEX IF NOT EXISTS i_prod_group ON products(group_id)"):
        try:
            ex(idx)
        except sqlite3.Error:
            pass

    if not q("SELECT 1 FROM settings WHERE k='mig_v2'", one=True):
        for k, old, new in (("referral_bonus", "10", "5"), ("preview_ttl", "600", "300")):
            row = q("SELECT v FROM settings WHERE k=?", (k,), one=True)
            if row and row["v"] == old:
                set_s(k, new)
        set_s("mig_v2", "1")

_S = {}                                          # settings cache (DB hit sirf pehli baar)

def get_s(k):
    if k in _S:
        return _S[k]
    r = q("SELECT v FROM settings WHERE k=?", (k,), one=True)
    v = r["v"] if r else DEFAULTS.get(k, "")
    _S[k] = v
    return v


def set_s(k, v):
    ex("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    _S.pop(k, None)


def prod(pid):
    return q("SELECT * FROM products WHERE id=?", (pid,), one=True)


def owned(uid, pid) -> bool:
    """user ne ye product pehle se kharid rakha hai? (admin ne kick kiya ho to False)"""
    return (q("SELECT 1 FROM purchases WHERE user_id=? AND product_id=?", (uid, pid), one=True) is not None
            and not is_kicked(uid, pid))


def owned_ids(uid) -> set:
    return {r["product_id"] for r in q(
        "SELECT DISTINCT product_id FROM purchases WHERE user_id=? "
        "AND product_id NOT IN (SELECT product_id FROM kicked_access WHERE user_id=?)", (uid, uid))}


def balance_of(uid):
    r = q("SELECT balance FROM users WHERE id=?", (uid,), one=True)
    return r["balance"] if r else 0


def ensure_user(u) -> bool:
    if q("SELECT 1 FROM users WHERE id=?", (u.id,), one=True):
        ex("UPDATE users SET name=?, username=? WHERE id=?", (u.full_name, u.username, u.id))
        return False
    ex("INSERT INTO users(id,name,username,joined) VALUES(?,?,?,?)",
       (u.id, u.full_name, u.username, int(time.time())))
    return True


# ---------------------------- kick / coupon / feedback helpers ----------------------------
FB_DELAY = 300                   # feedback: itne seconds (5 min) baad auto reaction
CP_WHY = {"inactive": "❌ invalid coupon", "expired": "⌛ this coupon has expired",
          "full": "😔 coupon limit is full - all slots are already claimed",
          "used": "❌ you have already used this coupon"}


def is_kicked(uid, pid) -> bool:
    """admin ne is user ko is product se kick kiya hai (Resend tak block)?"""
    return q("SELECT 1 FROM kicked_access WHERE user_id=? AND product_id=?", (uid, pid), one=True) is not None


def coupon_text(c) -> str:
    """'₹50 off' ya '20% off' (coupon row se)."""
    if float(c["flat"] or 0) > 0:
        return f"{inr(c['flat'])} off"
    return f"{c['percent'] or 0}% off"


def coupon_label(cid, pct=0) -> str:
    c = q("SELECT percent, flat FROM coupons WHERE id=?", (cid,), one=True)
    return coupon_text(c) if c else f"{pct}% off"


def coupon_expired(c) -> bool:
    return bool(c["expires_at"]) and c["expires_at"] <= time.time()


def claim_coupon(uid, cid):
    """Atomic claim. Returns (ok, reason). reason: ok / inactive / expired / full / used."""
    c = q("SELECT * FROM coupons WHERE id=?", (cid,), one=True)
    if not c or not c["active"]:
        return False, "inactive"
    now = int(time.time())
    row = q("SELECT redeemed FROM coupon_claims WHERE coupon_id=? AND user_id=?", (cid, uid), one=True)
    if row:                                            # pehle claim kar chuka hai
        if row["redeemed"]:
            return False, "used"
        if coupon_expired(c):
            return False, "expired"
        return True, "ok"
    if not ex("UPDATE coupons SET used=used+1 WHERE id=? AND active=1 AND (max_uses=0 OR used<max_uses) "
              "AND (expires_at=0 OR expires_at>?)", (cid, now)).rowcount:
        return False, ("expired" if coupon_expired(c) else "full")
    try:
        ex("INSERT INTO coupon_claims(coupon_id,user_id,ts,redeemed) VALUES(?,?,?,0)", (cid, uid, now))
    except sqlite3.IntegrityError:
        ex("UPDATE coupons SET used=used-1 WHERE id=? AND used>0", (cid,))
    return True, "ok"


def coupon_ok(uid, cid) -> bool:
    """checkout ke time: coupon abhi bhi valid + is user ne claim kiya + abhi use nahi hua."""
    c = q("SELECT * FROM coupons WHERE id=?", (cid,), one=True)
    if not c or not c["active"] or coupon_expired(c):
        return False
    r = q("SELECT redeemed FROM coupon_claims WHERE coupon_id=? AND user_id=?", (cid, uid), one=True)
    return bool(r) and not r["redeemed"]


# ---------------------------- admins & permissions ----------------------------
PERMS = {"products": "📦 products", "users": "👥 users", "coupons": "🎟 coupons",
         "payments": "🧾 manual payments", "settings": "⚙️ settings & api", "broadcast": "📢 broadcast",
         "reports": "📊 reports & graph"}
DEFAULT_PERMS = "products,users,coupons,payments,broadcast"


def is_owner(uid) -> bool:
    return uid in OWNER_IDS


def is_admin(uid) -> bool:
    return is_owner(uid) or q("SELECT 1 FROM admins WHERE id=?", (uid,), one=True) is not None


def has(uid, perm) -> bool:
    if is_owner(uid):
        return True
    r = q("SELECT perms FROM admins WHERE id=?", (uid,), one=True)
    return bool(r) and perm in (r["perms"] or "").split(",")


def all_admin_ids():
    return set(OWNER_IDS) | {r["id"] for r in q("SELECT id FROM admins")}


def perm_for(data: str):
    p = data.split(":")[0]
    if p in ("x_users", "x_export", "x_ud", "x_dm", "x_uq"):
        return "users"
    if p in ("x_rep", "x_graph"):
        return "reports"
    if p in ("x_coupons", "x_cnew", "x_cdel", "x_ctype", "x_cskip", "x_cdur", "x_cv",
             "x_cbc", "x_cbcok", "x_cus", "x_cpr"):
        return "coupons"
    if p in ("x_kick", "x_kv", "x_kp", "x_kr", "x_ko", "x_kok", "x_kd"):
        return "users"
    if p in ("x_wf", "x_wfa", "x_wfok", "x_scl", "x_scp", "x_scs"):
        return "owner"             # wallet me paisa daalna sirf owners ke liye
    if p in ("x_pnew", "x_prods", "x_pv", "x_ptog", "x_pclr", "x_pm", "x_pe", "x_skip", "x_done", "x_rord", "x_pmv") \
            or p.startswith("x_pg"):
        return "products"
    if p.startswith("x_bk"):
        return "owner"
    if p in ("x_mpend", "x_ma", "x_mv"):
        return "payments"
    if p in ("x_pay", "x_settings", "x_set", "x_tog", "x_stars", "x_age", "x_agenoop", "x_agereset", "x_ageon"):
        return "settings"
    if p == "x_bc":
        return "broadcast"
    if p.startswith("x_adm"):
        return "owner"
    return None      # x_menu / x_cancel -> any admin


# ---------------------------- ui helpers ----------------------------
def B(text, cb=None, style=None, url=None):
    kw = {"text": sc(text)}
    if cb:
        kw["callback_data"] = cb
    if url:
        kw["url"] = url
    if style:                      # primary = blue, success = green, danger = red
        kw["style"] = style
    return InlineKeyboardButton(**kw)


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows if r])


T = {k: sc(v) for k, v in {
    "prod": "📦 Products", "buys": "🛒 My Purchases", "wal": "👛 Wallet",
    "ref": "🎁 Refer & Earn", "prof": "👤 My Profile", "sup": "🆘 Support",
    "admin": "🛠 Admin Panel"}.items()}


def main_kb(uid=0):
    def K(k, st):
        return KeyboardButton(text=T[k], style=st)
    rows = [[K("prod", "primary"), K("buys", "primary")],
            [K("wal", "success"), K("ref", "success")],
            [K("prof", "primary"), K("sup", "danger")]]
    if is_admin(uid):
        rows.append([K("admin", "danger")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def support_row(style="danger"):
    """Support button for payment pages (admin can switch it on/off)."""
    link = get_s("support_link")
    if link and get_s("qr_support") == "1":
        return [B("🆘 support", url=link, style=style)]
    return None


def support_btn_row(style="danger"):
    """Support button for reject / admin messages (shown whenever a support link is set)."""
    link = get_s("support_link")
    return [B("🆘 support", url=link, style=style)] if link else None


UTR_HELP_DEFAULT = (
    "ℹ️ <b>what is utr / transaction id?</b>\n\n"
    "utr (unique transaction reference) is a <b>12-digit number</b> that every upi payment gets.\n\n"
    "<b>where to find it:</b>\n"
    "open your payment app (phonepe, google pay, paytm, fampay, bhim, etc.) → "
    "payment history → open this payment → look for <b>utr</b> / <b>upi ref no</b> / "
    "<b>transaction id</b> / <b>reference no</b>.\n\n"
    "send that 12-digit number here (numbers only).")


def utr_help_btn():
    """'What is UTR?' button. Admin can switch it off, or set a link instead of text."""
    if get_s("utr_help") != "1":
        return None
    custom = get_s("utr_help_text").strip()
    if re.match(r"^https?://\S+$", custom):
        return B("❓ what is utr no / transaction id ?", url=custom, style="primary")
    return B("❓ what is utr no / transaction id ?", "uh", "primary")


def prot() -> bool:
    return get_s("protect") == "1"


def track(chat_id, message_id, ttl=None):
    """button wala message yaad rakho; last use ke MENU_TTL_MIN baad auto delete hoga."""
    try:
        ex("INSERT OR REPLACE INTO ui_msgs(chat_id,message_id,exp) VALUES(?,?,?)",
           (chat_id, message_id, time.time() + (MENU_TTL_MIN * 60 if ttl is None else ttl)))
    except Exception as e:
        log.warning("track fail: %s", e)


async def purge_menus(chat_id, keep_id=0):
    """is chat ke purane menu / button messages hata do (naya menu aane par)."""
    for r in q("SELECT message_id FROM ui_msgs WHERE chat_id=? AND message_id!=?", (chat_id, keep_id)):
        try:
            await bot.delete_message(chat_id, r["message_id"])
        except Exception:
            pass
        ex("DELETE FROM ui_msgs WHERE chat_id=? AND message_id=?", (chat_id, r["message_id"]))


async def show(ev, text, markup=None):
    text = sc(text)
    if isinstance(ev, CallbackQuery):
        cid, mid = ev.message.chat.id, ev.message.message_id
        try:
            await ev.message.edit_text(text, reply_markup=markup)
            if markup:
                track(cid, mid)                      # use hua = timer dobara shuru (purane message bhi adopt ho jate hain)
        except TelegramBadRequest as e:
            if "not modified" in str(e):
                if markup:
                    track(cid, mid)
                return
            sent = await ev.message.answer(text, reply_markup=markup)
            if markup and sent:
                track(sent.chat.id, sent.message_id)
    else:
        sent = await ev.answer(text, reply_markup=markup)
        if markup and sent:
            track(sent.chat.id, sent.message_id)
            bg(purge_menus(sent.chat.id, sent.message_id))   # naya menu aaya -> purane menu hat jaye


async def say(chat_id, text, markup=None, protect=False, ttl=None, keep=False):
    try:
        sent = await bot.send_message(chat_id, sc(text), reply_markup=markup,
                                      protect_content=True if protect else None)
    except Exception as e:
        log.warning("send fail %s: %s", chat_id, e)
        return None
    if markup and not keep:
        track(chat_id, sent.message_id, ttl)
    return sent


async def send_item(chat_id, r):
    """Media/links are sent RAW (no small-caps) and protected (no save / forward)."""
    k, d, cap = r["kind"], r["data"], (r["caption"] or None)
    pc = True if prot() else None
    try:
        if k == "photo":
            return await bot.send_photo(chat_id, d, caption=cap, parse_mode=None, protect_content=pc)
        if k == "video":
            return await bot.send_video(chat_id, d, caption=cap, parse_mode=None, protect_content=pc)
        if k == "document":
            return await bot.send_document(chat_id, d, caption=cap, parse_mode=None, protect_content=pc)
        return await bot.send_message(chat_id, d, parse_mode=None, protect_content=pc)
    except Exception as e:
        log.warning("item send fail: %s", e)


# ---------------------------- MinorUPI gateway ----------------------------
_http = None


def http():
    """ek hi shared aiohttp session (har request par naya session nahi banta = fast)."""
    global _http
    if _http is None or _http.closed:
        _http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=50, ttl_dns_cache=300))
    return _http


async def gw(method, path, **kw):
    base = get_s("base_url").rstrip("/")
    headers = {"Authorization": f"Bearer {get_s('api_key')}"}
    timeout = aiohttp.ClientTimeout(total=60)   # render free tier cold start
    async with http().request(method, base + path, headers=headers, timeout=timeout, **kw) as r:
        try:
            return await r.json(content_type=None)
        except Exception:
            return {"success": False, "error": (await r.text())[:200]}


async def create_order(amount, note):
    if not get_s("api_key"):
        return None, "api key not set (admin panel)"
    try:
        res = await gw("POST", "/api/v1/orders",
                       json={"amount": round(float(amount), 2), "expiry_minutes": ORDER_EXPIRY_MIN, "note": note})
    except Exception as e:
        return None, str(e)
    if isinstance(res, dict) and res.get("success") and isinstance(res.get("data"), dict):
        return res["data"], ""
    return None, str((res or {}).get("error") or (res or {}).get("message") or res)


_tasks = set()


def bg(coro):
    """fire-and-forget task (logging must never slow down or break a payment)."""
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


# ---------------------------- payment log channels ----------------------------
def log_target(key):
    v = get_s(key).strip()
    if not v:
        return None
    return int(v) if re.fullmatch(r"-?\d+", v) else v


def who_line(uid) -> str:
    u = q("SELECT name, username FROM users WHERE id=?", (uid,), one=True)
    if not u:
        return f"<code>{uid}</code>"
    un = f" (@{esc(u['username'])})" if u["username"] else ""
    return f"{esc(u['name'] or '?')}{un} • <code>{uid}</code>"


def what_line(kind, pid) -> str:
    if kind == "wallet":
        return "wallet top-up"
    p = prod(pid)
    return esc(p["name"]) if p else "product"


def coupon_line(cid) -> str:
    if not cid:
        return ""
    c = q("SELECT code, percent FROM coupons WHERE id=?", (cid,), one=True)
    return f"🎟 coupon: <code>{esc(c['code'])}</code> ({c['percent']}% off)\n" if c else ""


_EXTRA_KEY = re.compile(r"utr|rrn|ref|txn|transaction|payer|vpa|upi|paid|bank|method|app|name|phone|email", re.I)
_SKIP_KEY = re.compile(r"qr|url|link|status|base64|signature|note|order_id|^id$|amount", re.I)


def gw_fields(info, limit=10):
    """Pull every useful field (utr, payer, vpa, bank ref ...) the gateway returned."""
    out = []

    def walk(d, pre=""):
        for k, v in d.items():
            if isinstance(v, dict):
                walk(v, f"{pre}{k}.")
                continue
            if v in (None, "") or isinstance(v, (list, tuple)):
                continue
            if _SKIP_KEY.search(str(k)) or not _EXTRA_KEY.search(str(k)):
                continue
            sv = str(v)
            if len(sv) <= 80:
                out.append((f"{pre}{k}".replace("_", " "), sv))
    if isinstance(info, dict):
        walk(info)
    return out[:limit]


async def log_send(key, text, photo=None):
    """Post to a log channel. Returns the sent message (or None). Never raises."""
    target = log_target(key)
    if target is None:
        return None
    try:
        if photo:
            return await bot.send_photo(target, photo, caption=sc(text))
        return await bot.send_message(target, sc(text))
    except Exception as e:
        log.warning("log channel %s fail: %s", key, e)
        return None


TAGS = {"pending": "🟡 <b>PENDING</b>", "approved": "✅ <b>SUCCESS • APPROVED</b>", "rejected": "❌ <b>REJECTED</b>",
        "paid": "✅ <b>SUCCESS • PAID</b>", "expired": "⌛ <b>EXPIRED</b>", "failed": "❌ <b>FAILED</b>",
        "cancelled": "🚫 <b>CANCELLED</b>"}
LINE = "━━━━━━━━━━━━━━━"


def mp_log_caption(mp, status, by="") -> str:
    via = "🤖 auto-detected from screenshot" if (mp["via"] or "typed") == "auto" else "⌨️ typed by user"
    cap = (f"{TAGS.get(status, status)}\n{LINE}\n"
           f"🧾 <b>manual payment #{mp['id']}</b>\n"
           f"👤 {who_line(mp['user_id'])}\n"
           f"🛍 {what_line(mp['kind'], mp['product_id'])}\n"
           f"💰 <b>{inr(mp['amount'])}</b>\n"
           f"{coupon_line(mp['coupon_id'])}"
           f"🔢 utr: <code>{esc(mp['utr'])}</code>\n"
           f"🔎 {via}\n"
           f"🏦 upi {mp['slot'] or 1}\n"
           f"🕒 {ist(mp['ts'])}")
    if by and status in ("approved", "rejected"):
        cap += (f"\n{LINE}\n{'✅ approved' if status == 'approved' else '❌ rejected'} by {esc(by)}"
                f" • {ist(time.time(), '%d %b, %I:%M %p')}")
    return cap


async def log_manual_new(mid):
    mp = q("SELECT * FROM manual_payments WHERE id=?", (mid,), one=True)
    if not mp:
        return
    m = await log_send("log_manual", mp_log_caption(mp, "pending"), photo=mp["photo"])
    if m:
        ex("UPDATE manual_payments SET log_chat=?, log_msg=? WHERE id=?", (m.chat.id, m.message_id, mid))
        ex("INSERT OR IGNORE INTO mp_cards(chat_id,message_id,mp_id) VALUES(?,?,?)", (m.chat.id, m.message_id, mid))


async def log_manual_update(mid, status, by):
    mp = q("SELECT * FROM manual_payments WHERE id=?", (mid,), one=True)
    if not mp:
        return
    if mp["log_chat"] and mp["log_msg"]:
        try:
            await bot.edit_message_caption(chat_id=mp["log_chat"], message_id=mp["log_msg"],
                                           caption=sc(mp_log_caption(mp, status, by)))
            return
        except Exception as e:
            log.warning("log edit fail: %s", e)
    await log_send("log_manual", mp_log_caption(mp, status, by), photo=mp["photo"])


async def log_auto(oid, status, info=None):
    p = q("SELECT * FROM payments WHERE order_id=?", (oid,), one=True)
    if not p:
        return
    fields = gw_fields(info)
    utr = next((v for k, v in fields if re.search(r"utr|rrn", k, re.I)), None)
    rest = [(k, v) for k, v in fields if v != utr]
    text = (f"{TAGS.get(status, status)}\n{LINE}\n"
            f"🤖 <b>auto payment (upi api)</b>\n"
            f"🧾 order: <code>{esc(oid)}</code>\n"
            f"👤 {who_line(p['user_id'])}\n"
            f"🛍 {what_line(p['kind'], p['product_id'])}\n"
            f"💰 <b>{inr(p['amount'])}</b>\n"
            f"{coupon_line(p['coupon_id'])}"
            + (f"🔢 utr: <code>{esc(utr)}</code>\n" if utr else ""))
    for k, v in rest:
        text += f"▫️ {esc(k)}: <code>{esc(v)}</code>\n"
    text += f"🕒 {ist(time.time())}"
    await log_send("log_auto", text)


def start_watch(oid):
    t = asyncio.create_task(watch_payment(oid))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


async def watch_payment(oid):
    while True:
        await asyncio.sleep(POLL_EVERY)
        try:
            st = await check_order(oid)
        except Exception as e:
            log.warning("watch error %s: %s", oid, e)
            continue
        if st != "pending":
            return


async def check_order(oid) -> str:
    p = q("SELECT * FROM payments WHERE order_id=?", (oid,), one=True)
    if not p:
        return "none"
    if p["status"] != "pending":
        return p["status"]
    st = ""
    info = None
    try:
        res = await gw("GET", get_s("status_path").format(order_id=oid))
        d = res.get("data") if isinstance(res, dict) and isinstance(res.get("data"), dict) else res
        st = str(d.get("status", "")).lower() if isinstance(d, dict) else ""
        info = d if isinstance(d, dict) else None
    except Exception as e:
        log.warning("status check fail %s: %s", oid, e)
    if st == "paid":                       # fulfil ONLY on strict "paid"
        await on_paid(oid, info)
        return "paid"
    if st in ("expired", "cancelled", "failed") or time.time() > p["expires"] + 90:
        final = st or "expired"
        if ex("UPDATE payments SET status=? WHERE order_id=? AND status='pending'", (final, oid)).rowcount:
            await drop_msg(p)
            bg(log_auto(oid, final if final in TAGS else "expired", info))
            rows = [[B("🔄 create new payment", f"rp:{oid}", "success")]]
            sr = support_row()
            if sr:
                rows.append(sr)
            await say(p["chat_id"], f"⌛ <b>payment {final}</b>\n\nno worries — tap below to create a fresh payment.",
                      kb(*rows))
        return final
    return "pending"


async def drop_msg(p):
    if p["msg_id"]:
        try:
            await bot.delete_message(p["chat_id"], p["msg_id"])
        except Exception:
            pass


async def on_paid(oid, info=None):
    # idempotent: only the first caller flips pending -> paid
    if not ex("UPDATE payments SET status='paid' WHERE order_id=? AND status='pending'", (oid,)).rowcount:
        return
    p = q("SELECT * FROM payments WHERE order_id=?", (oid,), one=True)
    await drop_msg(p)
    if p["kind"] == "wallet":
        ex("UPDATE users SET balance=balance+? WHERE id=?", (p["amount"], p["user_id"]))
        await say(p["chat_id"], f"✅ <b>payment received!</b>\n👛 {inr(p['amount'])} added to wallet.\n"
                                f"balance: {inr(balance_of(p['user_id']))}")
    else:
        await fulfil(p["user_id"], p["chat_id"], p["product_id"], p["amount"], "upi",
                     p["coupon_id"], ref="upi-" + oid)
    bg(log_auto(oid, "paid", info))


async def start_upi(uid, chat_id, amount, kind, pid=0, cid=0, note=""):
    d, err = await create_order(amount, note)
    if not d:
        await say(chat_id, f"❌ payment gateway error.\n<code>{esc(err)[:200]}</code>\ntry again later or contact support.",
                  kb(support_row()) if support_row() else None)
        return
    oid = str(d["order_id"])
    payable = float(d.get("payable_amount", amount))
    caption = (f"💳 <b>upi payment</b>\n\n💰 pay exactly: <b>{inr(payable)}</b>\n"
               f"⏳ valid for {ORDER_EXPIRY_MIN} minutes\n\n"
               "scan the qr or tap the button below. after paying, it confirms automatically ✅")
    rows = []
    if d.get("payment_url"):
        rows.append([B("📲 pay with any app • scan qr", url=d["payment_url"], style="success")])
    rows.append([B("🔄 check status", f"chk:{oid}", "primary")])
    sr = support_row()
    if sr:
        rows.append(sr)
    markup = kb(*rows)

    photo = None
    if d.get("upi_link"):                       # our own styled QR (falls back to gateway QR on any error)
        try:
            photo = await asyncio.to_thread(make_qr_card, d["upi_link"], payable)
        except Exception as e:
            log.warning("styled qr failed, using gateway qr: %s", e)
    if not photo and d.get("qr_base64"):
        try:
            photo = base64.b64decode(d["qr_base64"].split(",", 1)[-1])
        except Exception:
            photo = None
    msg = None
    if photo:
        try:
            msg = await bot.send_photo(chat_id, BufferedInputFile(photo, "pay.png"),
                                       caption=sc(caption), reply_markup=markup)
        except Exception as e:
            log.warning("qr send fail: %s", e)
    if not msg:
        msg = await bot.send_message(chat_id, sc(caption), reply_markup=markup)
    ex("INSERT OR REPLACE INTO payments VALUES(?,?,?,?,?,?,?,?,?,?)",
       (oid, uid, kind, pid, cid, float(amount), "pending", chat_id, msg.message_id,
        time.time() + ORDER_EXPIRY_MIN * 60))
    start_watch(oid)


# ---------------------------- aesthetic qr card ----------------------------
def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _font(size):
    from PIL import ImageFont
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf", "LiberationSans-Bold.ttf",
                 "Roboto-Bold.ttf", "/system/fonts/Roboto-Bold.ttf", "/system/fonts/DroidSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size), True
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size), False
    except TypeError:
        return ImageFont.load_default(), False


def render_qr_card(matrix, amount: float, sub: str = "Confirms automatically after payment") -> bytes:
    """Draws a styled payment card (gradient bg, rounded-dot QR). Returns PNG bytes."""
    import io
    from PIL import Image, ImageDraw, ImageFilter

    n = len(matrix)
    cell, quiet, M = 28, 3, 80                      # drawn at 2x, downscaled at the end
    P = (n + 2 * quiet) * cell                      # white panel size
    W = P + 2 * M
    px, py = M, 340
    H = py + P + 210
    C1, C2 = (49, 46, 129), (157, 23, 77)           # deep indigo -> deep rose (dark = scannable)

    bg = Image.new("RGB", (W, H))
    bd = ImageDraw.Draw(bg)
    for y in range(H):
        bd.line([(0, y), (W, y)], fill=_mix((18, 14, 46), (96, 32, 140), y / (H - 1)))
    bg = bg.convert("RGBA")
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.ellipse([-260, -260, 520, 520], fill=(255, 255, 255, 16))
    od.ellipse([W - 560, H - 520, W + 260, H + 300], fill=(255, 255, 255, 14))
    bg = Image.alpha_composite(bg, ov)

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([px, py + 16, px + P, py + P + 16], radius=80, fill=(0, 0, 0, 120))
    bg = Image.alpha_composite(bg, sh.filter(ImageFilter.GaussianBlur(22)))
    d = ImageDraw.Draw(bg)
    d.rounded_rectangle([px, py, px + P, py + P], radius=80, fill=(255, 255, 255))

    qx, qy = px + quiet * cell, py + quiet * cell

    def in_finder(r, c):
        return (r < 7 and c < 7) or (r < 7 and c >= n - 7) or (r >= n - 7 and c < 7)

    for r in range(n):
        for c in range(n):
            if matrix[r][c] and not in_finder(r, c):
                x, y = qx + c * cell, qy + r * cell
                d.rounded_rectangle([x + 1, y + 1, x + cell - 1, y + cell - 1],
                                    radius=int(cell * 0.38), fill=_mix(C1, C2, (r + c) / (2 * n)))

    def finder(r0, c0):
        x, y = qx + c0 * cell, qy + r0 * cell
        col = _mix(C1, C2, (r0 + c0) / (2 * n))
        d.rounded_rectangle([x, y, x + 7 * cell, y + 7 * cell], radius=int(2.3 * cell), fill=col)
        d.rounded_rectangle([x + cell, y + cell, x + 6 * cell, y + 6 * cell], radius=int(1.6 * cell), fill=(255, 255, 255))
        d.rounded_rectangle([x + 2 * cell, y + 2 * cell, x + 5 * cell, y + 5 * cell], radius=int(1.2 * cell), fill=col)

    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)

    def center_text(text, cy, font, fill, cx=W // 2):
        b = d.textbbox((0, 0), text, font=font)
        d.text((cx - (b[2] - b[0]) / 2 - b[0], cy - (b[3] - b[1]) / 2 - b[1]), text, font=font, fill=fill)

    f_title, _ = _font(58)
    f_amt, ttf = _font(100)
    f_sub, _ = _font(44)
    f_small, _ = _font(36)

    center_text("SCAN  &  PAY", 90, f_title, (235, 228, 255))
    amt = (f"₹{amount:,.2f}" if ttf else f"INR {amount:,.2f}")
    tb = d.textbbox((0, 0), amt, font=f_amt)
    tw = tb[2] - tb[0]
    d.rounded_rectangle([W // 2 - tw // 2 - 80, 150, W // 2 + tw // 2 + 80, 290], radius=70, fill=(255, 255, 255))
    center_text(amt, 220, f_amt, C1)

    pb = py + P
    center_text("Pay with any app  •  Scan QR", pb + 80, f_sub, (255, 255, 255))
    center_text(sub, pb + 145, f_small, (205, 195, 240))

    out = bg.convert("RGB").resize((W // 2, H // 2), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def make_qr_card(data: str, amount: float, sub: str = "Confirms automatically after payment") -> bytes:
    import qrcode
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0, box_size=1)
    qr.add_data(data)
    qr.make(fit=True)
    return render_qr_card(qr.get_matrix(), amount, sub)


# ---------------------------- purchase logic ----------------------------
def calc(p, cid):
    pct = 0
    if cid:
        c = q("SELECT percent, flat FROM coupons WHERE id=?", (cid,), one=True)
        if c and float(c["flat"] or 0) > 0:             # flat ₹ discount
            price = round(max(0.0, p["price"] - float(c["flat"])), 2)
            ratio = (price / p["price"]) if p["price"] > 0 else 0
            stars = math.ceil(p["stars"] * ratio) if p["stars"] else 0
            return int(round((1 - ratio) * 100)), price, stars
        pct = c["percent"] if c else 0
    price = round(p["price"] * (100 - pct) / 100, 2)
    stars = math.ceil(p["stars"] * (100 - pct) / 100) if p["stars"] else 0
    return pct, price, stars


DEFAULT_LINK_LABEL = "Demo Video"


def link_lines(pid) -> str:
    rows = q("SELECT * FROM media WHERE product_id=? AND role='preview' AND kind='link' ORDER BY id", (pid,))
    out = []
    for r in rows:
        lbl = (r["caption"] or "").strip()
        if not lbl or "click ➤ preview" in lbl.lower():        # purana default label -> naya
            lbl = DEFAULT_LINK_LABEL
        out.append(f'❤️‍🔥 Preview 👉 <b><a href="{esc(r["data"])}">{esc(lbl)}</a></b>')
    return "\n".join(out)


def product_text(p) -> str:
    """Name / price / stars auto-formatted inside one box (blockquote); description in its own box."""
    top = "━━━━━༺⚜༻━━━━━"
    price = (f"💰 <b>Offer</b> 👉 <b>{inr(p['price'])}</b> ✅ <s>{inr(p['mrp'])}</s> ❌"
             if p["mrp"] and p["mrp"] > p["price"] else f"💰 <b>Price</b> 👉 <b>{inr(p['price'])}</b> ✅")
    box = f"✅ <b>{esc(p['name'])}</b>\n{price}"
    if p["stars"] and get_s("stars_on") == "1":          # stars OFF -> user never sees any stars price
        box += f"\n⭐ <b>Stars</b> 👉 <b>{p['stars']}</b>"
    t = f"{top}\n\n<blockquote>{box}</blockquote>\n"
    direct = "✅ <b>Direct Video</b> <s>No link</s>"          # description ke upar (buttons se pehle) hamesha dikhta hai
    desc = esc(p["description"]) if p["description"] else ""
    t += f"\n<blockquote>{direct}{chr(10) + desc if desc else ''}</blockquote>\n"
    links = link_lines(p["id"])
    if links:
        t += f"\n{links}\n"
    t += f"\n{top}"
    return t


_warned = {}


def group_buttons(p) -> list:
    """Extra url buttons the admin added for this product's group message."""
    try:
        return [[B(lbl, url=url, style="primary")] for lbl, url in json.loads(p["group_btns"] or "[]")]
    except Exception:
        return []


def group_msg_text(p) -> str:
    desc = (p["group_desc"] or "").strip()
    body = esc(desc) if desc else ("this invite works <b>only for you</b> and only once. "
                                   "tap the button and send the join request — you will be approved instantly.")
    return "🔐 <b>private group access</b>\n\n" + body


async def send_group_invite(chat_id, p):
    """One link per buyer: only this user id can join, and the link dies after the first join."""
    if is_kicked(chat_id, p["id"]):                    # admin ne access hataya hai
        return await say(chat_id, "🚫 your access to this product was removed by admin. please contact support.",
                         kb(support_btn_row()) if support_btn_row() else None)
    gid = p["group_id"]
    try:
        mem = await bot.get_chat_member(gid, chat_id)
        if mem.status in ("member", "administrator", "creator"):
            return await say(chat_id, "✅ you are already inside the private group.",
                             kb(*group_buttons(p)) if group_buttons(p) else None)
    except Exception:
        pass                                           # can't check -> just try to make the link
    for r in q("SELECT link, chat_id FROM invites WHERE user_id=? AND product_id=? AND used=0", (chat_id, p["id"])):
        try:
            await bot.revoke_chat_invite_link(r["chat_id"], r["link"])
        except Exception:
            pass
        ex("UPDATE invites SET used=2 WHERE link=?", (r["link"],))
    try:
        link = await bot.create_chat_invite_link(
            gid, name=f"buyer {chat_id}"[:32], creates_join_request=True,
            expire_date=int(time.time()) + INVITE_TTL)
        ex("INSERT OR REPLACE INTO invites(link,user_id,product_id,chat_id,used,ts) VALUES(?,?,?,?,0,?)",
           (link.invite_link, chat_id, p["id"], gid, int(time.time())))
        rows = [[B("🔐 join private group", url=link.invite_link, style="success")]] + group_buttons(p)
        await say(chat_id, group_msg_text(p), kb(*rows), protect=True, keep=True)
    except Exception as e:
        log.warning("invite fail: %s", e)
        await say(chat_id, "⚠️ this group/channel is being updated right now. "
                           "please try <b>get again</b> from my purchases after some time.",
                  kb([B("🆘 support", url=get_s("support_link"), style="danger")]) if get_s("support_link") else None)
        if time.time() - _warned.get(p["id"], 0) > 3600:      # owners ko ghante me ek hi baar bolo
            _warned[p["id"]] = time.time()
            for oid in OWNER_IDS:
                await say(oid, f"⚠️ group invite failed for product #{p['id']} (user {chat_id}). "
                               f"group deleted / bot not admin? set a new private group in manage products.\n"
                               f"<code>{esc(e)[:200]}</code>")


async def send_direct_access(uid, p):
    """'purchased' / 'get private channel link again' par: product ke naam ka button -> seedha private channel
    (join-request nahi, user pehle se andar ho tab bhi). Link sirf is user ke liye; koi aur join kare to remove."""
    if is_kicked(uid, p["id"]):
        return await say(uid, "🚫 your access to this product was removed by admin. please contact support.",
                         kb(support_btn_row()) if support_btn_row() else None)
    link = await direct_link(uid, p)
    if not link:                                       # link ban nahi paya -> purana tarika + error handling
        return await send_group_invite(uid, p)
    desc = (p["group_desc"] or "").strip()
    body = esc(desc) if desc else "tap the button below to open your private channel. this button works <b>only for you</b>."
    rows = [[B(p["name"], url=link, style="success")]] + group_buttons(p)
    await say(uid, "🔐 <b>private channel access</b>\n\n" + body, kb(*rows), protect=True, keep=True)


async def deliver(chat_id, pid):
    p = prod(pid)
    await say(chat_id, f"✅ <b>{esc(p['name'])}</b> — your product is below 👇", protect=prot())
    for r in q("SELECT * FROM media WHERE product_id=? AND role='content' ORDER BY id", (pid,)):
        await send_item(chat_id, r)
    if p["group_id"]:
        await send_group_invite(chat_id, p)


async def send_feedback(uid, chat_id, pid, purchase_id):
    """Link ke neeche alag chhota feedback message: admin ke set kiye emoji buttons. 5 min baad silent auto-react."""
    emojis = react_emojis()
    btns = [B(e, f"fb:{purchase_id}:{i}", "primary") for i, e in enumerate(emojis)]
    sent = await say(chat_id, "⭐ <b>Service kaisi lagi?</b>\nHow was the service?\n\n"
                              "👇 emoji dabake batao / tap an emoji", kb(btns), keep=True)
    if not sent:
        return
    ex("INSERT OR REPLACE INTO feedback_pending(purchase_id,user_id,product_id,chat_id,message_id,due_at,done) "
       "VALUES(?,?,?,?,?,?,0)", (purchase_id, uid, pid, chat_id, sent.message_id, int(time.time()) + FB_DELAY))


async def fulfil(uid, chat_id, pid, price, method, cid=0, ref=None) -> bool:
    ref = ref or f"{method}-{uuid.uuid4().hex}"
    try:
        cur = ex("INSERT INTO purchases(user_id,product_id,price,method,ref,ts) VALUES(?,?,?,?,?,?)",
                 (uid, pid, price, method, ref, int(time.time())))
    except sqlite3.IntegrityError:
        return False                      # already fulfilled (idempotent)
    purchase_id = cur.lastrowid
    if cid:                               # coupon is user ke liye ab use ho gaya (claim count claim-time par badh chuka)
        ex("UPDATE coupon_claims SET redeemed=1 WHERE coupon_id=? AND user_id=?", (cid, uid))
    if is_kicked(uid, pid):               # paisa aa gaya par admin ne is product se block kiya hua hai -> deliver nahi
        await say(chat_id, "⚠️ payment received, but your access to this product is blocked by admin. "
                           "please contact support.", kb(support_btn_row()) if support_btn_row() else None)
        for oid in all_admin_ids():
            await say(oid, f"⚠️ kicked user <code>{uid}</code> paid for product #{pid} ({inr(price)}, {esc(method)}). "
                           "not delivered. use Kick User -> Resend Link to allow, or refund manually.")
        return True
    await deliver(chat_id, pid)
    try:
        await send_feedback(uid, chat_id, pid, purchase_id)
    except Exception as e:
        log.warning("feedback send fail: %s", e)
    return True


# ---------------------------- proof channel (auto post + privacy blur) ----------------------------
def mask_uid(uid) -> str:
    """74069***71 : shuru ke digits + 3 cross + last 2"""
    t = str(uid)
    return t[:-5] + "***" + t[-2:] if len(t) >= 6 else "***" + t[-2:]


def mask_utr(u) -> str:
    u = str(u or "")
    h = len(u) // 2
    return u[:h] + "•" * (len(u) - h)


_P_MONTH = re.compile(r"^(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t(ember)?)?|"
                      r"oct(ober)?|nov(ember)?|dec(ember)?)$", re.I)
_P_TIME = re.compile(r"^\d{1,2}[:.]\d{2}([:.]\d{2})?(am|pm)?$", re.I)
_P_AMPM = re.compile(r"^(am|pm|a\.m|p\.m)$", re.I)
_P_NUMDATE = re.compile(r"^\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}$")
_P_DAY = re.compile(r"^\d{1,2}(st|nd|rd|th)?$", re.I)
_P_YEAR = re.compile(r"^(19|20)\d{2}$")
_P_CUR = ("₹", "rs", "inr")


def _pclean(t):
    return t.strip(" ,;:|()[]{}\"'•·")


# label / UI words jo saaf rehne chahiye (private nahi). Koi bhi aur word (naam, number, id...) marker se dhaka jata hai.
_SAFE_WORDS = set("""
to from by paid pay paying debited credited credit debit sent send received receive money successfully successful
success transaction transactions transfer transferred details detail id upi ref reference no number num utr rrn
banking name bank account status completed complete payment payments of on at the and in for your you view history
again split expense share receipt contact support powered secure securely with fingerprint enjoy safer up activate now
rupees rupee only one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand lakh crore
phonepe paytm gpay google bhim amazon upi total amount date time scan qr code app message note remarks pending failed
reference id's txn order a an is are was as it this that be new help home back done ok close more less
balance cashback cash back offers offer rewards reward settings menu refresh copy report problem issue check request
requests pay again recent recents split bills bill recharge sale deal deals shop store buy get free off today
beneficiary sender receiver remitter utr's ifsc branch debited's holder mobile merchant paymentid seamless
axis yes hdfc sbi icici kotak union canara pnb idfc federal indusind airtel india post bandhan rbl baroda central
""".split())
_P_MASKED = re.compile(r"^[*xX\u2022\u00b7]{3,}[\w@.\-]*$")       # app ne khud mask kiya: ******6964@ptyes, XXXX2202


def proof_covers(words, upis, amount, utr, names=()):
    """words: [{t,x,y,w,h,ln}] -> ([(x,y,w,h)], anchors).
    Marker SIRF private values par: naam, id/number, doosre UPI, UTR ka baaki aadha hissa, status-bar etc.
    Saaf rehta hai: label words (Ref No, Transaction ID, UTR...), amount, date/time, shop ki UPI id, UTR ke pehle 6 digit.
    anchors = kitne 'pakke' cheezein (UPI / UTR / amount) mili - 0 ho to image post nahi hogi."""
    covers, anchors = [], 0
    if not words:
        return covers, anchors
    hs_ = sorted(w["h"] for w in words)
    med = hs_[len(hs_) // 2] or 1                       # normal text ki unchai (bade ad / logo text ko pehchanne ke liye)
    lines = {}
    for w in words:
        lines.setdefault(w["ln"], []).append(w)
    try:
        amt = float(amount)
    except Exception:
        amt = None
    amt_s = str(int(amt)) if amt is not None and amt == int(amt) else None
    for ws in lines.values():
        ws.sort(key=lambda w: w["x"])
        toks = [_pclean(w["t"]) for w in ws]
        n_ = len(ws)
        keep = [False] * n_
        part = {}                                       # idx -> kitna hissa (0-1) saaf rahega (UTR)
        # 1) shop ki UPI id (1-3 tukdo me bante ho sakte hain)
        for i in range(n_):
            for n in (1, 2, 3):
                if i + n > n_:
                    break
                j = "".join(toks[i:i + n]).lower().strip(".")
                if "@" not in j:
                    continue
                if any(difflib.SequenceMatcher(None, j, u.lower()).ratio() >= 0.85 and
                       (n == 1 or all(t.lower().strip(".") in u.lower() for t in toks[i:i + n]))
                       for u in upis if u):
                    tot = sum(len(toks[k]) for k in range(i, i + n))
                    vis, cum = max(1, tot // 2), 0              # UPI id: sirf pehla aadha hissa saaf
                    for k in range(i, i + n):
                        d = len(toks[k])
                        if cum + d <= vis:
                            part[k] = 1.0
                        elif cum < vis:
                            part[k] = max(0.05, (vis - cum - 0.4) / d)
                        cum += d
                    anchors += 1
                    break
        # 1b) payee ka naam (settings wala): har word ka pehla aadha hissa saaf, baaki marker
        nwords_ = [x.lower() for nm in names for x in re.findall(r"[A-Za-z]{3,}", nm or "")]
        if nwords_:
            for i in range(n_):
                t_ = re.sub(r"[^A-Za-z]", "", toks[i])
                if len(t_) >= 3 and i not in part and (t_.lower() in nwords_ or
                                                       difflib.get_close_matches(t_.lower(), nwords_, 1, 0.8)):
                    part[i] = max(0.05, (max(1, len(t_) // 2) - 0.4) / len(toks[i]))
        # 2) 12 digit UTR / Ref No (1-3 tukdo): pehle 6 digit saaf, baaki marker
        for i in range(n_):
            for n in (1, 2, 3):
                if i + n > n_ or not all(re.fullmatch(r"\d+", toks[k] or "x") for k in range(i, i + n)):
                    continue
                if len("".join(toks[i:i + n])) != 12:
                    continue
                anchors += 1
                cum = 0
                for k in range(i, i + n):
                    d = len(toks[k])
                    if cum + d <= 6:
                        part[k] = 1.0
                    elif cum < 6:
                        fr = (6 - cum - 0.6) / d
                        if fr > 0:
                            part[k] = fr
                    cum += d
        # 3) payment amount (₹ ko OCR kuch bhi padh sakta hai: 249, %49, ¥49 ...)
        for i in range(n_):
            raw = toks[i].lower()
            num = raw
            for c in _P_CUR:
                num = num.replace(c, "")
            num = num.replace(",", "").replace("/-", "").strip(" .")
            try:
                v = float(num)
            except ValueError:
                v = None
            ok_amt = amt is not None and v is not None and abs(v - amt) < 0.001
            if not ok_amt and amt_s:
                dg = re.sub(r"\D", "", toks[i])
                ok_amt = (bool(dg) and len(dg) <= len(amt_s) + 1 and dg.endswith(amt_s)
                          and len(toks[i]) <= len(dg) + 2)
            if ok_amt:
                keep[i] = True
                anchors += 1
            elif "@" not in toks[i] and re.search(r"\d", toks[i]) and (ws[i]["h"] >= 1.7 * med or "₹" in toks[i]):
                keep[i] = True                          # bada (display size) number / ₹ wala = amount: kabhi marker nahi
        # 4) date / time (sirf us line me jisme month / AM-PM / numeric date ho)
        has_dt = any(_P_MONTH.match(t.rstrip(".")) or _P_NUMDATE.match(t) or _P_AMPM.match(t) or
                     (_P_TIME.match(t) and t[-2:].lower() in ("am", "pm")) for t in toks)
        if has_dt:
            for i, t in enumerate(toks):
                t2 = t.rstrip(".")
                if _P_TIME.match(t) or _P_AMPM.match(t) or _P_NUMDATE.match(t) or _P_MONTH.match(t2):
                    keep[i] = True
                if _P_MONTH.match(t2):
                    if i > 0 and _P_DAY.match(toks[i - 1]):
                        keep[i - 1] = True
                    if i + 1 < n_ and (_P_YEAR.match(toks[i + 1]) or _P_DAY.match(toks[i + 1])):
                        keep[i + 1] = True
                        if _P_DAY.match(toks[i + 1]) and i + 2 < n_ and _P_YEAR.match(toks[i + 2]):
                            keep[i + 2] = True
        # 5) label words + app ke apne masked values saaf; baaki sab par marker
        for i, w in enumerate(ws):
            t = toks[i]
            if i in part:                                # UTR / UPI / naam: pehla aadha hissa saaf, baaki marker
                if part[i] < 1.0:
                    covers.append((w["x"] + w["w"] * part[i], w["y"], w["w"] * (1 - part[i]), w["h"], True))
                continue
            low = re.sub(r"[^a-z']", "", t.lower())
            if keep[i] or _P_MASKED.match(t) or (low and not re.search(r"\d", t) and
                                                 (low in _SAFE_WORDS or
                                                  (len(low) >= 5 and difflib.get_close_matches(low, _SAFE_WORDS, 1, 0.82)))):
                continue
            if not re.search(r"[A-Za-z0-9@]", t):        # akela symbol / bullet: chhod do
                continue
            strong = bool(re.search(r"[A-Za-z0-9].*@|@.*[A-Za-z0-9]|\d", t))   # number / id / upi = hamesha marker
            if strong and w.get("c", 100) < 40 and len(t) <= 3:
                continue                                 # icon / graphic se bana chhota junk
            if not strong and (w.get("c", 100) < 30 or w["h"] > 2.6 * med):
                continue                                 # kam-confidence junk ya bade ad / logo ke akshar: private nahi
            covers.append((w["x"], w["y"], w["w"], w["h"], strong))
    return covers, anchors


def _local_word_passes(data: bytes):
    """tesseract (agar server par ho) se kai tarah ke passes: [[words], ...]"""
    import pytesseract
    from PIL import Image, ImageOps
    base = Image.open(io.BytesIO(data)).convert("RGB")
    jobs = [(base, 1.0, 6), (base, 1.0, 11)]
    g = ImageOps.autocontrast(ImageOps.grayscale(base))
    jobs.append((g.resize((base.width * 2, base.height * 2), Image.LANCZOS), 2.0, 6))
    inv = ImageOps.invert(g)                                  # dark-mode screenshots (safed text, kaali zameen)
    jobs.append((inv, 1.0, 11))
    jobs.append((inv.resize((int(base.width * 1.5), int(base.height * 1.5)), Image.LANCZOS), 1.5, 6))
    passes = []
    for im, sc_, psm in jobs:
        d = pytesseract.image_to_data(im, config=f"--psm {psm}", output_type=pytesseract.Output.DICT)
        ws = []
        for i in range(len(d["text"])):
            t = (d["text"][i] or "").strip()
            try:
                conf = float(d["conf"][i])
            except Exception:
                conf = -1
            if not t or conf < 0:
                continue
            ws.append({"t": t, "x": d["left"][i] / sc_, "y": d["top"][i] / sc_, "w": d["width"][i] / sc_,
                       "h": d["height"][i] / sc_, "ln": (d["block_num"][i], d["par_num"][i], d["line_num"][i]),
                       "c": conf})
        passes.append(ws)
    return passes


async def _ocr_space_words(data: bytes):
    """ocr.space overlay: har word ke box. (scale nahi lagate taaki coordinates image ke hi rahen)"""
    form = aiohttp.FormData()
    form.add_field("apikey", get_s("ocr_key") or "helloworld")
    form.add_field("language", "eng")
    form.add_field("OCREngine", "2")
    form.add_field("isOverlayRequired", "true")
    form.add_field("file", data, filename="shot.jpg", content_type="image/jpeg")
    async with http().post("https://api.ocr.space/parse/image", data=form,
                           timeout=aiohttp.ClientTimeout(total=30)) as r:
        j = await r.json(content_type=None)
    if j.get("IsErroredOnProcessing"):
        raise RuntimeError(str(j.get("ErrorMessage"))[:150])
    ws = []
    for pr in j.get("ParsedResults") or []:
        for li, line in enumerate(((pr.get("TextOverlay") or {}).get("Lines")) or []):
            for wd in line.get("Words") or []:
                ws.append({"t": wd.get("WordText", ""), "x": wd["Left"], "y": wd["Top"], "w": wd["Width"],
                           "h": wd["Height"], "ln": li})
    return [ws]


def _render_mark(data: bytes, covers) -> bytes:
    """Original screenshot jaisa ka waisa; sirf private values par safed marker (rounded box)."""
    from PIL import Image, ImageDraw
    im = Image.open(io.BytesIO(data)).convert("RGB")
    W, H = im.size
    boxes = sorted(((x, y, x + w, y + h) for x, y, w, h in covers), key=lambda b: (round(b[1] / 6), b[0]))
    merged = []                                     # ek hi line ke paas-paas boxes jodo (saaf dikhe)
    for b_ in boxes:
        if merged:
            m = merged[-1]
            hh = max(m[3] - m[1], b_[3] - b_[1])
            same_line = min(m[3], b_[3]) - max(m[1], b_[1]) > 0.4 * hh
            if same_line and b_[0] - m[2] < 0.9 * hh:
                merged[-1] = [min(m[0], b_[0]), min(m[1], b_[1]), max(m[2], b_[2]), max(m[3], b_[3])]
                continue
        merged.append(list(b_))
    d = ImageDraw.Draw(im)
    for x0, y0, x1, y1 in merged:
        px, py = max(3, (y1 - y0) * 0.25), max(2, (y1 - y0) * 0.18)
        box = (max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py))
        d.rounded_rectangle(box, radius=max(4, (y1 - y0) * 0.35), fill=(255, 255, 255), outline=(176, 176, 176))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _vote_covers(per_pass):
    """per_pass: [[(x,y,w,h,strong)]]. Strong (number/id/upi) = kisi bhi pass me mila to marker.
    Baaki text: kam se kam 2 passes me (ya 1 hi pass ho to usme) mile tabhi marker - OCR ki ek galti se label na dhake."""
    quorum = 2 if len(per_pass) >= 3 else 1

    def hit(c, other):
        cx, cy = c[0] + c[2] / 2, c[1] + c[3] / 2
        return any(o[0] - 2 <= cx <= o[0] + o[2] + 2 and o[1] - 2 <= cy <= o[1] + o[3] + 2 for o in other)
    out = []
    for pi, cs in enumerate(per_pass):
        for c in cs:
            if c[4]:
                out.append(c[:4])
                continue
            votes = 1 + sum(1 for pj, oc in enumerate(per_pass) if pj != pi and hit(c, oc))
            if votes >= quorum:
                out.append(c[:4])
    return out


async def proof_image(raw: bytes, upis, amount, utr, names=()):
    """Privacy-safe proof screenshot (jpeg bytes) ya None (agar text safely detect na ho paye)."""
    data = _shrink(raw)
    per_pass, anchors, nwords = [], 0, 0

    def _collect(passes):
        nonlocal anchors, nwords
        for ws in passes:
            c, a_ = proof_covers(ws, upis, amount, utr, names)
            per_pass.append(c)
            anchors = max(anchors, a_)
            nwords = max(nwords, len(ws))
    try:
        _collect(await asyncio.to_thread(_local_word_passes, data))
    except Exception as e:                           # tesseract nahi hai / fail
        log.info("proof local ocr: %s", e)
    if not anchors:
        try:
            per_pass.clear()
            _collect(await _ocr_space_words(data))
        except Exception as e:
            log.warning("proof ocr.space fail: %s", e)
    covers = _vote_covers(per_pass)
    # safety: text theek se padha hi nahi gaya to image post nahi karte (warna private cheez khuli reh sakti hai)
    if not covers or not anchors or nwords < 8:
        return None
    return await asyncio.to_thread(_render_mark, data, covers)


def proof_flag(mp) -> bool:
    v = mp["proof_post"]
    return (get_s("proof_auto") == "1") if v is None else bool(v)


def mp_kb(mp):
    rows = [[B("✅ approve", f"x_ma:{mp['id']}:1", "success"), B("❌ reject", f"x_ma:{mp['id']}:0", "danger")]]
    if mp["kind"] != "wallet":
        rows.append([B(f"📣 auto post in proof channel: {'✅' if proof_flag(mp) else '❌'}",
                       f"x_mpp:{mp['id']}", "primary")])
    return kb(*rows)


def proof_targets():
    """Saare proof channels (setting me comma se alag). Purani single value bhi chalti hai."""
    out = []
    for tok in re.split(r"[,\s]+", (get_s("proof_channel") or "").strip()):
        if not tok:
            continue
        t = int(tok) if re.fullmatch(r"-?\d+", tok) else tok
        if t not in out:
            out.append(t)
    return out


def _plain_len(h) -> int:
    return len(re.sub(r"<[^>]+>", "", h or ""))


async def post_proof(mid) -> str:
    """Approved purchase ka proof (masked id + marked screenshot + footer) SAARE proof channels me."""
    mp = q("SELECT * FROM manual_payments WHERE id=?", (mid,), one=True)
    if not mp or mp["status"] != "approved" or mp["kind"] == "wallet":
        return ""
    chans = proof_targets()
    if not chans:
        return "⚠️ proof channel is not set (admin panel → settings → proof channels)"
    if mp["proof_done"]:
        return "📣 already posted in proof channel"
    p = prod(mp["product_id"])
    sc_ = slot_cfg(mp["slot"] or 1)
    cap = sc(f"✅ <b>verified purchase</b>\n\n🛍 {esc(p['name'] if p else 'product')}\n💰 {inr(mp['amount'])}\n"
             f"🆔 user: <code>{mask_uid(mp['user_id'])}</code>\n🔢 utr: <code>{mask_utr(mp['utr'])}</code>\n"
             f"🕒 {ist(mp['ts'], '%d %b %Y, %I:%M %p')}")
    footer = (get_s("proof_footer") or "").strip()
    cap_f = cap + (f"\n\n{footer}" if footer and _plain_len(cap) + 2 + _plain_len(footer) <= 1000 else "")
    img = None
    try:
        buf = await bot.download(mp["photo"])
        upis = [u for u in (get_s("manual_upi"), get_s("manual_upi2"), sc_["upi"]) if u]
        names = [n for n in (get_s("manual_name"), get_s("manual_name2"), sc_["name"]) if n]
        img = await proof_image(buf.read(), upis, mp["amount"], mp["utr"], names)
    except Exception as e:
        log.warning("proof image fail #%s: %s", mid, e)
    ok, bad, ref = 0, [], None
    for ch in chans:
        for caption in ((cap_f, cap) if cap_f != cap else (cap,)):      # footer ka html galat ho to bina footer
            try:
                if img:
                    msg = await bot.send_photo(ch, ref or BufferedInputFile(img, "proof.jpg"), caption=caption)
                    if ref is None and getattr(msg, "photo", None):
                        ref = msg.photo[-1].file_id                       # dobara upload nahi
                else:
                    await bot.send_message(ch, caption)
                ok += 1
                break
            except Exception as e:
                err = str(e)
                if caption is cap_f and cap_f != cap and "parse" in err.lower():
                    continue
                log.warning("proof post fail #%s -> %s: %s", mid, ch, e)
                bad.append(f"{ch}: {err[:60]}")
                break
    if not ok:
        return f"⚠️ could not post in proof channel: {bad[0] if bad else '?'} (bot must be admin there)"
    ex("UPDATE manual_payments SET proof_done=1 WHERE id=?", (mid,))
    st = "📣 posted in proof channel" if len(chans) == 1 else f"📣 posted in {ok}/{len(chans)} proof channels"
    if not img:
        st += " (text only - screenshot could not be marked safely)"
    if bad:
        st += "\n⚠️ failed: " + "; ".join(bad)
    return st


async def _proof_notify(mid, chat_id):
    try:
        st = await post_proof(mid)
        if st:
            await say(chat_id, st)
    except Exception as e:
        log.warning("proof notify fail: %s", e)


# ---------------------------- manual payment ----------------------------
def mp_caption(mp, status_line="") -> str:
    u = q("SELECT name FROM users WHERE id=?", (mp["user_id"],), one=True)
    if mp["kind"] == "wallet":
        what = "wallet top-up"
    else:
        p = prod(mp["product_id"])
        what = p["name"] if p else "product"
    cap = (f"🧾 <b>manual payment #{mp['id']}</b>\n"
           f"👤 {esc(u['name'] if u else '?')} (<code>{mp['user_id']}</code>)\n"
           f"🛍 {esc(what)}\n💰 {inr(mp['amount'])}\n🔢 utr: <code>{esc(mp['utr'])}</code>\n"
           f"🏦 upi {mp['slot'] or 1}\n"
           f"🕒 {ist(mp['ts'], '%d %b %Y, %I:%M %p')}")
    if status_line:
        cap += f"\n\n{status_line}"
    return cap


async def send_mp_card(chat_id, mp):
    markup = None
    if mp["status"] == "pending":
        markup = mp_kb(mp)
    try:
        msg = await bot.send_photo(chat_id, mp["photo"], caption=sc(mp_caption(mp)), reply_markup=markup)
        ex("INSERT OR REPLACE INTO mp_cards(chat_id,message_id,mp_id) VALUES(?,?,?)",
           (chat_id, msg.message_id, mp["id"]))
    except Exception as e:
        log.warning("mp card fail %s: %s", chat_id, e)


def slot_cfg(n):
    sfx = "" if n == 1 else "2"
    return {"upi": get_s("manual_upi" + sfx), "qr": get_s("manual_qr" + sfx),
            "name": get_s("manual_name" + sfx) or get_s("manual_name") or "Shop"}


def slot_ok(n):
    c = slot_cfg(n)
    return bool(c["upi"] or c["qr"])


async def start_manual(uid, chat_id, amount, kind, pid, cid, state: FSMContext, force_slot=None):
    # user ko hamesha pehla (upi 1) QR dikhta hai. upi 2 sirf "qr not working" dabane par (force_slot=2)
    slot = force_slot or (1 if slot_ok(1) else (2 if slot_ok(2) else None))
    if slot is None:
        return await say(chat_id, "❌ manual payment is not set up yet. please contact support.",
                         kb(support_row()) if support_row() else None)
    cfg = slot_cfg(slot)
    upi, name, qr_id = cfg["upi"], cfg["name"], cfg["qr"]
    await state.clear()
    await state.set_state(US.shot)
    await state.update_data(kind=kind, pid=pid, cid=cid, amount=float(amount), slot=slot)
    desc = get_s("manual_desc").strip()
    caption = (f"🧾 <b>manual payment</b>\n\n💰 pay exactly: <b>{inr(amount)}</b>\n"
               + (f"🏦 upi id: <code>{esc(upi)}</code>\n" if upi else "")
               + (f"\n📝 {esc(desc)}\n" if desc else "")
               + "\n1️⃣ scan the qr and pay with any app\n"
                 "2️⃣ send the payment <b>screenshot</b> here 📸\n"
                 "3️⃣ utr / transaction id is detected automatically ✅\n\n"
                 "your order activates after admin approval ✅")
    # layout:  [ qr not working | payment done ]
    #          [ cancel         | support      ]
    first_slot = 1 if slot_ok(1) else 2
    other = 2 if slot == 1 else 1
    top = []
    if slot == first_slot and slot_ok(other):          # 2nd qr par ye button dobara nahi aata
        top.append(B("⚠️ qr not working", "qnw", "primary"))
    top.append(B("✅ payment done", "pdn", "success"))
    bottom = [B("❌ cancel", "mx", "danger")] + (support_row("primary") or [])
    markup = kb(top, bottom)
    photo = None
    if upi:
        link = f"upi://pay?pa={quote(upi, safe='')}&pn={quote(name, safe='')}&am={float(amount):.2f}&cu=INR"
        try:
            photo = BufferedInputFile(
                await asyncio.to_thread(make_qr_card, link, float(amount), "Send screenshot after paying"),
                "pay.png")
        except Exception as e:
            log.warning("manual styled qr failed: %s", e)
    if photo is None and qr_id:
        photo = qr_id
    sent = None
    try:
        if photo is not None:
            sent = await bot.send_photo(chat_id, photo, caption=sc(caption), reply_markup=markup)
        else:
            sent = await bot.send_message(chat_id, sc(caption), reply_markup=markup)
    except Exception as e:
        log.warning("manual qr send fail: %s", e)
        sent = await bot.send_message(chat_id, sc(caption), reply_markup=markup)
    if sent:                                         # purana QR page apne aap hat jayega
        ex("INSERT INTO del_queue VALUES(?,?,?)", (chat_id, sent.message_id, time.time() + MANUAL_PAGE_TTL))
        await state.update_data(qr_msg=sent.message_id)


class QRLoader:
    """Instant 'preparing your QR' message with a small animation; removed when the QR is ready."""
    STEPS = ["🔌 connecting to secure gateway", "🧩 generating your qr code", "🔐 securing your payment",
             "⚡ almost ready, hold on"]
    SPIN = "◐◓◑◒"

    def __init__(self, chat_id, title=None, steps=None):
        self.chat_id, self.msg, self.task = chat_id, None, None
        self.title = title or "QR Code / Scanner preparing…"
        self.steps = steps or self.STEPS

    def _text(self, i):
        pct = min(92, 8 + i * 11)
        filled = pct // 10
        bar = "▰" * filled + "▱" * (10 - filled)
        step = self.steps[min(i // 2, len(self.steps) - 1)]
        head = f"{self.SPIN[i % 4]} <b>{self.title}</b>\n\n"      # title raw -> CAPITAL bold = bada dikhta hai
        body = sc(f"{bar}  <b>{pct}%</b>\n{step}\n\n<i>please wait, do not tap again ✨</i>")
        return head + body

    async def start(self):
        try:
            self.msg = await bot.send_message(self.chat_id, self._text(0))
        except Exception as e:
            log.warning("loader send fail: %s", e)
            return
        self.task = asyncio.create_task(self._run())

    async def _run(self):
        i = 1
        while True:
            await asyncio.sleep(0.9)
            try:
                await self.msg.edit_text(self._text(i))
            except Exception:
                pass
            i += 1

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except BaseException:
                pass
        if self.msg:
            try:
                await self.msg.delete()
            except Exception:
                pass


_qr_busy = set()


async def pay_route(uid, chat_id, amount, kind, pid, cid, note, state: FSMContext):
    """Admin decides: auto (MinorUPI API) or manual (UTR + screenshot)."""
    if uid in _qr_busy:                          # user tapped again while the first QR is still being made
        return
    _qr_busy.add(uid)
    loader = QRLoader(chat_id)
    await loader.start()                         # shows up instantly, before any slow work
    try:
        if get_s("pay_mode") == "manual":
            await start_manual(uid, chat_id, amount, kind, pid, cid, state)
        else:
            await start_upi(uid, chat_id, amount, kind, pid, cid, note)
    finally:
        await loader.stop()
        _qr_busy.discard(uid)


# ====================================================================
#                              USER SIDE
# ====================================================================
user = Router()


class US(StatesGroup):
    coupon = State()
    custom = State()
    utr = State()
    shot = State()


# ----- 18+ disclaimer: 1st time aur block ke baad dobara /start par -----
AGE_TEXT = ("This is adults only Bot!\n"
            "The content available on this bot may contain pornographic materials.\n"
            "This bot is strictly limited to those over 18 or of legal age in your jurisdiction, "
            "whichever is greater.\n"
            "This bot is, fully compliant with the RTA (Restricted to Adults) code.")


AGE_BTN = "I'm 18 or older - Start Bot now"
_AGE_KEEP = re.compile(r"(@\w+|/\w+|(?:[\w-]+\.)+[a-zA-Z]{2,}(?:/[^\s<]*)?)")


def age_text():
    """Bot wala small-caps font; links, @username, tags waise hi rehte hain."""
    out = []
    for part in _KEEP.split(get_s("age_text") or AGE_TEXT):
        if not part:
            continue
        if _KEEP.fullmatch(part):
            out.append(part)
        else:
            out.extend(x if i % 2 else sc(x) for i, x in enumerate(_AGE_KEEP.split(part)))
    return "".join(out)


def age_button(cb="age_ok"):
    return B(get_s("age_btn") or AGE_BTN, cb, "primary")


async def age_gate(handler, event, data):
    """Jab tak user button na dabaye, na koi menu chalega na koi button."""
    u = event.from_user
    is_cb = isinstance(event, CallbackQuery)
    chat = (event.message.chat if event.message else None) if is_cb else event.chat
    if (not u or is_admin(u.id) or get_s("age_on") == "0" or (chat and chat.type != "private")
            or (is_cb and event.data == "age_ok")
            or (not is_cb and event.successful_payment)          # payment kabhi na ruke
            or q("SELECT 1 FROM age_gate WHERE user_id=? AND ok=1", (u.id,), one=True)):
        return await handler(event, data)
    parts = [] if is_cb else (event.text or "").split(maxsplit=1)
    arg = parts[1] if len(parts) == 2 and parts[0].startswith("/start") else ""   # referral / coupon link yaad rakho
    ex("INSERT INTO age_gate(user_id,ok,arg) VALUES(?,0,?) ON CONFLICT(user_id) DO UPDATE SET "
       "arg=CASE WHEN excluded.arg='' THEN arg ELSE excluded.arg END", (u.id, arg))
    await bot.send_message(u.id, age_text(), reply_markup=kb([age_button()]),
                           disable_web_page_preview=True)
    if is_cb:
        await event.answer()


user.message.outer_middleware(age_gate)
user.callback_query.outer_middleware(age_gate)


@user.callback_query(F.data == "age_ok")
async def c_age_ok(c: CallbackQuery, state: FSMContext):
    row = q("SELECT ok, arg FROM age_gate WHERE user_id=?", (c.from_user.id,), one=True)
    await c.answer()
    if row and row["ok"]:
        return                                    # double click
    ex("INSERT OR REPLACE INTO age_gate(user_id,ok,arg) VALUES(?,1,'')", (c.from_user.id,))
    try:
        await c.message.delete()
    except Exception:
        pass
    msg = c.message.model_copy(update={"from_user": c.from_user}).as_(bot)
    await cmd_start(msg, CommandObject(command="start", args=(row["arg"] if row else "") or None), state)


@user.my_chat_member(F.chat.type == "private")
async def on_bot_blocked(ev: ChatMemberUpdated):
    if ev.new_chat_member.status == "kicked":     # user ne bot block kiya -> agli baar disclaimer phir
        ex("DELETE FROM age_gate WHERE user_id=?", (ev.from_user.id,))


# ----- /start -----
@user.message(CommandStart())
async def cmd_start(m: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    new = ensure_user(m.from_user)
    arg = command.args or ""
    if new and arg.startswith("ref_") and arg[4:].isdigit():
        rid = int(arg[4:])
        if rid != m.from_user.id and q("SELECT 1 FROM users WHERE id=?", (rid,), one=True):
            bonus = float(get_s("referral_bonus") or 0)
            ex("UPDATE users SET referred_by=? WHERE id=?", (rid, m.from_user.id))
            ex("UPDATE users SET refs=refs+1, balance=balance+? WHERE id=?", (bonus, rid))
            await say(rid, f"🎉 new referral joined! {inr(bonus)} added to your wallet.")
    await m.answer(sc(f"👋 welcome <b>{esc(m.from_user.first_name)}</b>!"), reply_markup=main_kb(m.from_user.id))
    if arg.startswith("cp_") and arg[3:].isdigit():          # proof channel coupon "claim" link
        ok, why = claim_coupon(m.from_user.id, int(arg[3:]))
        if ok:
            return await coupon_products_msg(m.from_user.id, int(arg[3:]))
        await say(m.chat.id, CP_WHY.get(why, "❌ invalid coupon"))
    await products_view(m)                       # full product list right after /start


# ----- menu buttons (registered first so they work even inside a state) -----
async def products_view(ev):
    rows = q("SELECT * FROM products WHERE active=1 ORDER BY sort, id")
    if not rows:
        return await show(ev, "📦 no products available yet.")
    mine = owned_ids(ev.from_user.id)
    btns = [[B(("✅ " if p["id"] in mine else "") + f"{p['name']} • {inr(p['price'])}",
               f"prod:{p['id']}", "success" if p["id"] in mine else "primary")] for p in rows]
    await show(ev, "📦 <b>products</b>\n\nchoose a product 👇", kb(*btns))


@user.message(F.text == T["prod"])
async def m_products(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    await products_view(m)


async def direct_link(uid, p):
    """Buyer ke liye seedha link (join-request nahi): member_limit=1 + expiry.
    Agar koi aur is link se join kare to on_member_update use turant remove kar deta hai."""
    if is_kicked(uid, p["id"]):
        return None
    now = int(time.time())
    row = q("SELECT link FROM direct_links WHERE user_id=? AND product_id=? AND used=0 AND ts>? "
            "ORDER BY ts DESC LIMIT 1", (uid, p["id"], now - DIRECT_REUSE), one=True)
    if row:
        return row["link"]
    try:
        ex("DELETE FROM direct_links WHERE ts<?", (now - 86400,))
        l = await bot.create_chat_invite_link(p["group_id"], name=f"buyer {uid}"[:32],
                                              member_limit=1, expire_date=now + DIRECT_TTL)
    except Exception as e:
        log.warning("direct link fail (product %s): %s", p["id"], e)
        return None
    ex("INSERT OR REPLACE INTO direct_links(link,user_id,product_id,chat_id,used,ts) VALUES(?,?,?,?,0,?)",
       (l.invite_link, uid, p["id"], p["group_id"], now))
    return l.invite_link


async def purchases_view(ev):
    uid = ev.from_user.id
    rows = q("""SELECT p.id, p.name, p.group_id, COUNT(*) n, MAX(pu.ts) ts FROM purchases pu
                JOIN products p ON p.id=pu.product_id WHERE pu.user_id=?
                AND NOT EXISTS (SELECT 1 FROM kicked_access k WHERE k.user_id=pu.user_id AND k.product_id=pu.product_id)
                GROUP BY p.id ORDER BY ts DESC""", (uid,))
    if not rows:
        return await show(ev, "🛒 <b>my purchases</b>\n\nyou have not bought anything yet.")
    links = {}
    grp = [r for r in rows if r["group_id"]][:25]
    if grp:
        res = await asyncio.gather(*(direct_link(uid, r) for r in grp), return_exceptions=True)
        links = {r["id"]: l for r, l in zip(grp, res) if isinstance(l, str)}
    btns = []
    for r in rows:
        name = f"{r['name']}" + (f" (x{r['n']})" if r["n"] > 1 else "")
        if r["id"] in links:        # poora naam, ek button = seedha private group/channel
            btns.append([B(name, url=links[r["id"]], style="success")])
        else:
            btns.append([B(name, f"mp:{r['id']}", "success")])
    await show(ev, "🛒 <b>my purchases</b>\n\ntap a product name to open its private channel directly 👇\n\n"
                   "⚠️ <i>these buttons are made only for you - if anyone else joins through them, "
                   "they are removed automatically.</i>", kb(*btns))


@user.message(F.text == T["buys"])
async def m_buys(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    await purchases_view(m)


async def wallet_view(ev):
    bal = balance_of(ev.from_user.id)
    rows = [[B("₹10", "wa:10", "success"), B("₹100", "wa:100", "success")],
            [B("₹200", "wa:200", "success"), B("₹500", "wa:500", "success")],
            [B("✏️ add custom amount", "wc", "primary")]]
    await show(ev, f"👛 <b>wallet</b>\n\n💰 balance: <b>{inr(bal)}</b>\n\nselect amount to add 👇", kb(*rows))


@user.message(F.text == T["wal"])
async def m_wallet(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    await wallet_view(m)


@user.message(Command("product", "products"))
async def cmd_product(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    await products_view(m)


@user.message(Command("refer"))
async def cmd_refer(m: Message, state: FSMContext):
    await m_refer(m, state)


@user.message(F.text == T["ref"])
async def m_refer(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    me = await bot.get_me()
    u = q("SELECT refs FROM users WHERE id=?", (m.from_user.id,), one=True)
    link = f"https://t.me/{me.username}?start=ref_{m.from_user.id}"
    await show(m, f"🎁 <b>refer & earn</b> 💸\n\nearn <b>{inr(get_s('referral_bonus'))}</b> for every friend "
                  f"who joins with your link!\n\n👥 your referrals: {u['refs']}\n\n🔗 your link:\n{link}")


@user.message(F.text == T["prof"])
async def m_profile(m: Message, state: FSMContext):
    await state.clear()
    ensure_user(m.from_user)
    u = q("SELECT * FROM users WHERE id=?", (m.from_user.id,), one=True)
    n = q("SELECT COUNT(*) n FROM purchases WHERE user_id=?", (m.from_user.id,), one=True)["n"]
    await show(m, f"👤 <b>VIP MEMBER CARD  •  VERIFIED</b>\n\n✨ <b>ACCOUNT OVERVIEW</b>\n"
                  f"╭ 🆔 Member ID: {u['id']}\n"
                  f"├ 👤 Name: {esc(u['name'])}\n"
                  f"├ 📦 Packs Owned: {n} Lifetime\n"
                  f"├ 👛 Wallet Balance: {inr(u['balance'])}\n"
                  f"├ 👥 Referrals: {u['refs']} Users\n"
                  f"╰ ♾️ Status: Active VIP Pass")


@user.message(F.text == T["sup"])
async def m_support(m: Message, state: FSMContext):
    await state.clear()
    link = get_s("support_link")
    if not link:
        return await show(m, "🆘 support link is not set yet.")
    await show(m, "🆘 <b>support</b>\n\ntap below to contact us 👇", kb([B("💬 open support", url=link, style="primary")]))


# ----- products -----
@user.callback_query(F.data == "products")
async def c_products(c: CallbackQuery):
    await products_view(c)
    await c.answer()


def react_emojis() -> list:
    return (get_s("react_emojis") or "").split()[:3] or ["👍", "🔥", "❤️"]


def prod_kb(uid, p):
    """[ 👍 n | 🔥 n | ❤️ n ]   [ 👥 N purchased | buy now / purchased ]   [ preview | proof dekho ]   [ back ]"""
    pid = p["id"]
    cnt = {r["idx"]: r["n"] for r in q("SELECT idx, COUNT(*) n FROM prod_reacts WHERE product_id=? GROUP BY idx", (pid,))}
    mine = q("SELECT idx FROM prod_reacts WHERE product_id=? AND user_id=?", (pid, uid), one=True)
    rows = [[B(f"{e} {cnt.get(i, 0)}", f"rx:{pid}:{i}", "success" if mine and mine["idx"] == i else "primary")
             for i, e in enumerate(react_emojis())]]
    n = q("SELECT COUNT(DISTINCT user_id) n FROM purchases WHERE product_id=?", (pid,), one=True)["n"]
    buy = (B("✅ purchased", f"own:{pid}", "success") if owned(uid, pid)
           else B("🛒 buy now", f"buy:{pid}:0", "success"))
    rows.append([B(f"👥 {n} purchased", f"cnt:{pid}", "primary"), buy])
    row3 = []
    if q("SELECT 1 FROM media WHERE product_id=? AND role='preview' AND kind IN ('photo','video')", (pid,), one=True):
        row3.append(B("🖼 preview", f"pv:{pid}", "primary"))
    if get_s("proof_link"):
        row3.append(B("🧾 proof dekho", url=get_s("proof_link"), style="danger"))
    if row3:
        rows.append(row3)
    rows.append([B("🔙 back", "products")])
    return kb(*rows)


@user.callback_query(F.data.startswith("prod:"))
async def c_prod(c: CallbackQuery):
    p = prod(int(c.data.split(":")[1]))
    if not p or not p["active"]:
        return await c.answer(sc("not available"), show_alert=True)
    await show(c, product_text(p), prod_kb(c.from_user.id, p))
    await c.answer()


_rx_last = {}


@user.callback_query(F.data.startswith("rx:"))
async def c_react(c: CallbackQuery):
    _, pid, idx = c.data.split(":")
    pid, idx = int(pid), int(idx)
    p = prod(pid)
    if not p or not p["active"] or idx >= len(react_emojis()):
        return await c.answer()
    uid = c.from_user.id
    now = time.time()
    if now - _rx_last.get(uid, 0) < 1:
        return await c.answer()
    _rx_last[uid] = now
    cur = q("SELECT idx FROM prod_reacts WHERE product_id=? AND user_id=?", (pid, uid), one=True)
    if cur and cur["idx"] == idx:                       # dobara dabane par reaction hat jata hai
        ex("DELETE FROM prod_reacts WHERE product_id=? AND user_id=?", (pid, uid))
    else:
        ex("INSERT OR REPLACE INTO prod_reacts(product_id,user_id,idx) VALUES(?,?,?)", (pid, uid, idx))
    try:
        await c.message.edit_reply_markup(reply_markup=prod_kb(uid, p))
    except Exception as e:
        log.info("react edit: %s", e)
    await c.answer()


@user.callback_query(F.data.startswith("fb:"))
async def c_feedback(c: CallbackQuery):
    """Feedback emoji button: vote product ke reaction counter (prod_reacts) me jata hai. Ek purchase = ek vote."""
    try:
        _, pu_id, idx = c.data.split(":")
        pu_id, idx = int(pu_id), int(idx)
    except Exception:
        return await c.answer()
    row = q("SELECT * FROM feedback_pending WHERE purchase_id=?", (pu_id,), one=True)
    if not row or row["user_id"] != c.from_user.id or idx >= len(react_emojis()):
        return await c.answer()
    # atomic: sirf pehla click (ya auto-job) jeetega
    if not ex("UPDATE feedback_pending SET done=1 WHERE purchase_id=? AND done=0", (pu_id,)).rowcount:
        try:
            await c.message.edit_reply_markup(reply_markup=None)       # chup-chaap buttons hata do
        except Exception:
            pass
        return await c.answer()                                         # koi text / alert nahi
    ex("INSERT OR REPLACE INTO prod_reacts(product_id,user_id,idx) VALUES(?,?,?)",
       (row["product_id"], row["user_id"], idx))
    try:
        await c.message.edit_text(sc("🙏 thanks for your feedback! / dhanyavaad!"), reply_markup=None)
    except Exception:
        pass
    await c.answer()


async def coupon_products_msg(uid, cid):
    """Coupon claim hone ke baad: products ke buttons (coupon pehle se laga hua)."""
    c = q("SELECT * FROM coupons WHERE id=?", (cid,), one=True)
    if not c:
        return
    mine = owned_ids(uid)
    btns = []
    for p in q("SELECT * FROM products WHERE active=1 ORDER BY sort, id")[:40]:
        if p["id"] in mine or is_kicked(uid, p["id"]):
            continue
        btns.append([B(f"{p['name']} • {inr(calc(p, cid)[1])}", f"buy:{p['id']}:{cid}", "success")])
    if not btns:
        return await say(uid, f"✅ coupon <code>{esc(c['code'])}</code> claimed! no product available right now.")
    await say(uid, f"✅ coupon <code>{esc(c['code'])}</code> claimed — <b>{coupon_text(c)}</b>\n\n"
                   "choose a product 👇 (discount is applied at checkout)", kb(*btns), keep=True)


@user.callback_query(F.data.startswith("cpc:"))
async def c_coupon_claim(c: CallbackQuery):
    cid = int(c.data.split(":")[1])
    ensure_user(c.from_user)
    ok, why = claim_coupon(c.from_user.id, cid)
    if not ok:
        return await c.answer(sc(CP_WHY.get(why, "❌ invalid coupon")), show_alert=True)
    await c.answer(sc("✅ coupon claimed"))
    await coupon_products_msg(c.from_user.id, cid)


@user.callback_query(F.data.startswith("cnt:"))
async def c_count(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    n = q("SELECT COUNT(DISTINCT user_id) n FROM purchases WHERE product_id=?", (pid,), one=True)["n"]
    await c.answer(sc(f"{n} people have purchased this"), show_alert=False)


_link_last = {}


@user.callback_query(F.data.startswith("own:"))
async def c_owned(c: CallbackQuery):
    """'purchased' dabane par: naya one-time private channel/group link (sirf isi user id ke liye)."""
    pid = int(c.data.split(":")[1])
    uid = c.from_user.id
    p = prod(pid)
    if not p or not owned(uid, pid):                    # sirf asli buyer ko link milega
        return await c.answer(sc("not purchased"), show_alert=True)
    if not p["group_id"]:                               # is product me private channel set nahi
        return await c.answer(sc("✅ you already purchased this. open it from My Purchases"), show_alert=True)
    now = time.time()
    if now - _link_last.get(uid, 0) < 5:                # baar baar dabane par ignore (link spam / flood)
        return await c.answer(sc("⏳ please wait a few seconds"))
    _link_last[uid] = now
    await c.answer(sc("🔐 sending your private channel link..."))
    await send_direct_access(uid, p)                    # product-name button -> seedha channel


@user.callback_query(F.data.startswith("pv:"))
async def c_preview(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    previews = q("SELECT * FROM media WHERE product_id=? AND role='preview' AND kind IN ('photo','video') "
                 "ORDER BY id", (pid,))
    if not previews:
        return await c.answer(sc("no preview available"), show_alert=True)
    ttl = int(float(get_s("preview_ttl") or 600))
    chat_id = c.message.chat.id
    await c.answer()
    for r in previews:
        msg = await send_item(chat_id, r)
        if msg:
            ex("INSERT INTO del_queue VALUES(?,?,?)", (chat_id, msg.message_id, time.time() + ttl))
    links = link_lines(pid)
    text = (f"🔗 <b>preview links</b>\n\n{links}\n\n" if links else "") + \
           f"🖼 preview auto-deletes in {max(1, ttl // 60)} min."
    note = await say(chat_id, text, protect=prot())
    if note:
        ex("INSERT INTO del_queue VALUES(?,?,?)", (chat_id, note.message_id, time.time() + ttl))


# ----- buy menu -----
async def buy_view(ev, pid, cid=0):
    p = prod(pid)
    if not p or not p["active"]:
        return await show(ev, "❌ product not available.")
    if is_kicked(ev.from_user.id, pid):
        return await show(ev, "🚫 your access to this product was removed by admin. please contact support.",
                          kb(support_btn_row()) if support_btn_row() else kb([B("🔙 back", "products", "danger")]))
    if cid and not coupon_ok(ev.from_user.id, cid):      # coupon expire / use ho chuka -> bina coupon
        cid = 0
    pct, price, stars = calc(p, cid)
    bal = balance_of(ev.from_user.id)
    text = f"🛒 <b>{esc(p['name'])}</b>\n\n💰 price: <b>{inr(price)}</b>"
    if pct:
        text += f"  (<s>{inr(p['price'])}</s> • {coupon_label(cid, pct)} 🎟)"
    text += "\n\nchoose payment method 👇"
    rows = []
    if price <= 0:
        rows.append([B("🎁 claim free", f"pw:{pid}:{cid}", "success")])
    else:
        rows.append([B(f"📲 pay upi qr {inr(price)}", f"pu:{pid}:{cid}", "success")])
        if stars and get_s("stars_on") == "1":
            rows.append([B(f"⭐ pay with stars ({stars})", f"ps:{pid}:{cid}", "primary")])
        rows.append([B(f"👛 pay from wallet ({inr(bal)})", f"pw:{pid}:{cid}", "primary")])
    if not cid:
        rows.append([B("🎟 use coupon code", f"pc:{pid}", "primary")])
    rows.append([B("🔙 back", "products", "danger")])
    await show(ev, text, kb(*rows))


@user.callback_query(F.data.startswith("buy:"))
async def c_buy(c: CallbackQuery):
    _, pid, cid = c.data.split(":")
    pid, cid = int(pid), int(cid)
    if owned(c.from_user.id, pid):
        return await c.answer(sc("✅ you already purchased this"), show_alert=True)
    if is_kicked(c.from_user.id, pid):
        return await c.answer(sc("🚫 access removed by admin. please contact support"), show_alert=True)
    await buy_view(c, pid, cid)
    await c.answer()


@user.callback_query(F.data.startswith("pu:"))
async def c_pay_upi(c: CallbackQuery, state: FSMContext):
    _, pid, cid = c.data.split(":")
    pid, cid = int(pid), int(cid)
    p = prod(pid)
    if not p or not p["active"]:
        return await c.answer(sc("not available"), show_alert=True)
    if owned(c.from_user.id, pid):
        return await c.answer(sc("✅ you already purchased this"), show_alert=True)
    if is_kicked(c.from_user.id, pid):
        return await c.answer(sc("🚫 access removed by admin. please contact support"), show_alert=True)
    if c.from_user.id in _qr_busy:
        return await c.answer(sc("⏳ your qr is being prepared, please wait..."))
    if cid and not coupon_ok(c.from_user.id, cid):
        return await c.answer(sc("❌ coupon expired / already used"), show_alert=True)
    _, price, _ = calc(p, cid)
    await c.answer()
    await pay_route(c.from_user.id, c.message.chat.id, price, "product", pid, cid,
                    f"{p['name']} | user {c.from_user.id}", state)


@user.callback_query(F.data.startswith("ps:"))
async def c_pay_stars(c: CallbackQuery):
    _, pid, cid = c.data.split(":")
    pid, cid = int(pid), int(cid)
    p = prod(pid)
    if not p or not p["active"]:
        return await c.answer(sc("not available"), show_alert=True)
    if owned(c.from_user.id, pid):
        return await c.answer(sc("✅ you already purchased this"), show_alert=True)
    if is_kicked(c.from_user.id, pid):
        return await c.answer(sc("🚫 access removed by admin. please contact support"), show_alert=True)
    if get_s("stars_on") != "1":
        return await c.answer(sc("stars payment is not available right now"), show_alert=True)
    if cid and not coupon_ok(c.from_user.id, cid):
        return await c.answer(sc("❌ coupon expired / already used"), show_alert=True)
    _, _, stars = calc(p, cid)
    if stars < 1:
        return await c.answer(sc("stars price not set"), show_alert=True)
    await bot.send_invoice(
        chat_id=c.from_user.id, title=sc(p["name"])[:32],
        description=sc(p["description"] or p["name"])[:255],
        payload=f"p:{pid}:{cid}", provider_token="", currency="XTR",
        prices=[LabeledPrice(label=sc(p["name"])[:32], amount=stars)])
    await c.answer()


@user.pre_checkout_query()
async def pre_checkout(pq: PreCheckoutQuery):
    """Last check before telegram takes the stars: product live, price unchanged, stars on."""
    err = None
    try:
        _, pid, cid = pq.invoice_payload.split(":")
        pid, cid = int(pid), int(cid)
        p = prod(pid)
        if pq.currency != "XTR":
            err = "invalid currency"
        elif get_s("stars_on") != "1":
            err = "stars payment is not available right now"
        elif not p or not p["active"]:
            err = "this product is not available right now"
        elif is_kicked(pq.from_user.id, pid):
            err = "access removed by admin. please contact support"
        elif cid and not coupon_ok(pq.from_user.id, cid):
            err = "this coupon is no longer valid"
        else:
            _, _, stars = calc(p, cid)
            if int(pq.total_amount) != int(stars):
                err = "the price changed, please open the product again"
    except Exception:
        err = "invalid payment"
    if err:
        await pq.answer(ok=False, error_message=err[:200])
    else:
        await pq.answer(ok=True)


async def log_stars_paid(uid, pid, stars, price, cid, charge):
    text = (f"{TAGS['paid']}\n{LINE}\n"
            f"⭐ <b>stars payment</b>\n"
            f"👤 {who_line(uid)}\n"
            f"🛍 {what_line('product', pid)}\n"
            f"⭐ <b>{stars} stars</b> ({inr(price)})\n"
            f"{coupon_line(cid)}"
            f"🧾 charge: <code>{esc(charge)}</code>\n"
            f"🕒 {ist(time.time())}")
    if log_target("log_stars") is not None:
        await log_send("log_stars", text)
    else:                                       # no log channel -> owners get it
        for oid in OWNER_IDS:
            await say(oid, text)


@user.message(F.successful_payment)
async def stars_paid(m: Message):
    """Telegram sends this ONLY after the stars were really received - delivery happens here and nowhere earlier."""
    sp = m.successful_payment
    if sp.currency != "XTR":
        return
    try:
        _, pid, cid = sp.invoice_payload.split(":")
        pid, cid = int(pid), int(cid)
    except Exception:
        return
    charge = sp.telegram_payment_charge_id
    p = prod(pid)
    if not p:
        for oid in OWNER_IDS:
            await say(oid, f"⚠️ stars received but product #{pid} not found. user <code>{m.from_user.id}</code>, "
                           f"charge <code>{esc(charge)}</code>")
        return await say(m.chat.id, "⚠️ payment received but the product was not found. please contact support.",
                         kb(support_btn_row()) if support_btn_row() else None)
    _, price, _ = calc(p, cid)
    first = ex("INSERT OR IGNORE INTO stars_payments(charge_id,user_id,product_id,coupon_id,stars,price,ts) "
               "VALUES(?,?,?,?,?,?,?)",
               (charge, m.from_user.id, pid, cid, int(sp.total_amount), price, int(time.time()))).rowcount
    await fulfil(m.from_user.id, m.chat.id, pid, price, "stars", cid, ref="stars-" + charge)
    if first:
        bg(log_stars_paid(m.from_user.id, pid, int(sp.total_amount), price, cid, charge))


@user.callback_query(F.data.startswith("pw:"))
async def c_pay_wallet(c: CallbackQuery):
    _, pid, cid = c.data.split(":")
    pid, cid = int(pid), int(cid)
    p = prod(pid)
    if not p or not p["active"]:
        return await c.answer(sc("not available"), show_alert=True)
    if owned(c.from_user.id, pid):
        return await c.answer(sc("✅ you already purchased this"), show_alert=True)
    if is_kicked(c.from_user.id, pid):
        return await c.answer(sc("🚫 access removed by admin. please contact support"), show_alert=True)
    if cid and not coupon_ok(c.from_user.id, cid):
        return await c.answer(sc("❌ coupon expired / already used"), show_alert=True)
    _, price, _ = calc(p, cid)
    uid = c.from_user.id
    if price > 0:
        if not ex("UPDATE users SET balance=balance-? WHERE id=? AND balance>=?", (price, uid, price)).rowcount:
            return await c.answer(sc("❌ not enough wallet balance"), show_alert=True)
    ok = await fulfil(uid, c.message.chat.id, pid, price, "wallet" if price > 0 else "free", cid)
    if not ok and price > 0:
        ex("UPDATE users SET balance=balance+? WHERE id=?", (price, uid))
    await c.answer()


@user.callback_query(F.data.startswith("pc:"))
async def c_coupon(c: CallbackQuery, state: FSMContext):
    pid = int(c.data.split(":")[1])
    await state.set_state(US.coupon)
    await state.update_data(pid=pid)
    await show(c, "🎟 send your coupon code:", kb([B("🔙 back", f"buy:{pid}:0", "danger")]))
    await c.answer()


@user.callback_query(F.data.startswith("chk:"))
async def c_check(c: CallbackQuery):
    st = await check_order(c.data[4:])
    msg = "✅ paid" if st == "paid" else "⏳ not paid yet" if st == "pending" else f"status: {st}"
    await c.answer(sc(msg))


@user.callback_query(F.data.startswith("rp:"))
async def c_renew(c: CallbackQuery, state: FSMContext):
    """Expired payment -> create a fresh one with the same details."""
    oid = c.data[3:]
    p = q("SELECT * FROM payments WHERE order_id=?", (oid,), one=True)
    if not p or p["user_id"] != c.from_user.id:
        try:
            await c.message.delete()
        except Exception:
            pass
        return await c.answer(sc("this payment is expired"), show_alert=True)
    if p["kind"] == "product":
        pr = prod(p["product_id"])
        if not pr or not pr["active"]:
            return await c.answer(sc("product not available"), show_alert=True)
    if not ex("UPDATE payments SET status='renewed' WHERE order_id=? AND status IN ('expired','cancelled','failed')",
              (oid,)).rowcount:
        return await c.answer(sc("already created"), show_alert=True)
    try:
        await c.message.delete()
    except Exception:
        pass
    await c.answer()
    await pay_route(c.from_user.id, c.message.chat.id, p["amount"], p["kind"], p["product_id"],
                    p["coupon_id"], f"{p['kind']} renew | user {c.from_user.id}", state)


# ----- my purchases -----
@user.callback_query(F.data == "purchases")
async def c_buys(c: CallbackQuery):
    await purchases_view(c)
    await c.answer()


@user.callback_query(F.data.startswith("mp:"))
async def c_mp(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    p = prod(pid)
    last = q("SELECT MAX(ts) t, COUNT(*) n FROM purchases WHERE user_id=? AND product_id=?",
             (c.from_user.id, pid), one=True)
    if not p or not last["n"] or is_kicked(c.from_user.id, pid):
        return await c.answer(sc("not found"), show_alert=True)
    when = ist(last["t"])
    text = f"🛒 <b>{esc(p['name'])}</b>\n\n📅 last bought: {when}\n🔢 times bought: {last['n']}"
    rows = [[B("🔐 Get private channel link again" if p["group_id"] else "📥 get again", f"mg:{pid}", "success")]]
    rows.append([B("🔙 back", "purchases", "danger")])
    await show(c, text, kb(*rows))
    await c.answer()


@user.callback_query(F.data.startswith("mg:"))
async def c_mg(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    if is_kicked(c.from_user.id, pid) or not q("SELECT 1 FROM purchases WHERE user_id=? AND product_id=?",
                                               (c.from_user.id, pid), one=True):
        return await c.answer(sc("not purchased"), show_alert=True)
    p = prod(pid)
    now = time.time()
    if now - _link_last.get(c.from_user.id, 0) < 5:
        return await c.answer(sc("⏳ please wait a few seconds"))
    _link_last[c.from_user.id] = now
    await c.answer()
    if p and p["group_id"]:
        await send_direct_access(c.from_user.id, p)     # product-name button -> seedha channel
    else:
        await deliver(c.message.chat.id, pid)


# ----- wallet -----
@user.callback_query(F.data.startswith("wa:"))
async def c_wa(c: CallbackQuery, state: FSMContext):
    amt = float(c.data.split(":")[1])
    await c.answer()
    await pay_route(c.from_user.id, c.message.chat.id, amt, "wallet", 0, 0,
                    f"wallet topup | user {c.from_user.id}", state)


@user.callback_query(F.data == "wc")
async def c_wc(c: CallbackQuery, state: FSMContext):
    await state.set_state(US.custom)
    await show(c, "✏️ send the amount you want to add (e.g. 150):", kb([B("🔙 back", "wallet", "danger")]))
    await c.answer()


@user.callback_query(F.data == "wallet")
async def c_wallet(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await wallet_view(c)
    await c.answer()


# ----- state inputs -----
@user.message(US.coupon)
async def got_coupon(m: Message, state: FSMContext):
    pid = (await state.get_data()).get("pid")
    code = (m.text or "").strip().upper()
    c = q("SELECT * FROM coupons WHERE code=? AND active=1", (code,), one=True)
    ok, why = claim_coupon(m.from_user.id, c["id"]) if c else (False, "inactive")
    if not ok:
        return await show(m, CP_WHY.get(why, "❌ invalid coupon") + "\n\nsend another code:",
                          kb([B("🔙 back", f"buy:{pid}:0", "danger")]))
    await state.clear()
    await buy_view(m, pid, c["id"])


@user.message(US.custom)
async def got_custom(m: Message, state: FSMContext):
    try:
        amt = float((m.text or "").replace("₹", "").strip())
        assert 1 <= amt <= 100000
    except Exception:
        return await show(m, "❌ send a valid amount (1 - 100000):")
    await state.clear()
    await pay_route(m.from_user.id, m.chat.id, amt, "wallet", 0, 0,
                    f"wallet topup | user {m.from_user.id}", state)


# ----- UTR auto detection (screenshot -> ocr -> 12 digit utr) -----
# Kai tarah se try karta hai: original + enhanced (dark-mode invert, upscale) + top-crop + black/white,
# ocr.space engine 2/1, optional Gemini vision (key ho to), aur local tesseract. Har ocr text par
# lenient parser chalta hai (O->0, l->1, spaces, 4-4-4 grouping, value next line me, etc).
_UTR_NUM = re.compile(r"(?<![\d+])(?:\d{4}[ \-]?\d{4}[ \-]?\d{4}|\d{12})(?!\d)")
_KEY_STRONG = re.compile(r"u\s?t\s?r|rrn|upi\s*ref|ref(?:erence)?\.?\s*(?:no|num|number|id)?|bank\s*ref", re.I)
_KEY_WEAK = re.compile(r"transaction|txn|upi\s*(?:id|trans)|payment\s*id|order\s*id", re.I)
_CONF = str.maketrans({"O": "0", "o": "0", "Q": "0", "D": "0", "I": "1", "l": "1", "|": "1", "!": "1",
                       "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2"})
_DIGITISH = set("0123456789OoQDIl|!SsBZz-")
_LEAD_NOISE = re.compile(r"^[\s:.\-#•|=]*(?:no\.?|num(?:ber)?\.?|id)?[\s:.\-#•|=]*", re.I)


def _digits_from(rest: str):
    """rest = text right after a label. Join digit-like tokens (OCR confusions fixed) until exactly 12 digits."""
    rest = _LEAD_NOISE.sub("", rest)
    cum = ""
    for tok in rest.split()[:6]:
        if not set(tok) <= _DIGITISH or sum(ch.isdigit() for ch in tok) * 2 < len(tok):
            break
        cum += re.sub(r"\D", "", tok.translate(_CONF))
        if len(cum) == 12:
            return cum
        if len(cum) > 12:
            break
    return None


def extract_utr_scored(text):
    """-> (score, utr) or None. score>=3 means a utr/ref label was found next to the number."""
    if not text:
        return None
    lines = text.replace("\r", "\n").split("\n")
    found = []                                   # (score, index, utr)
    for i, line in enumerate(lines):
        # 1) label ke baad ka number (OCR galtiyan theek karke) - sabse reliable
        for km in _KEY_STRONG.finditer(line):
            num = _digits_from(line[km.end():])
            if not num and not line[km.end():].strip(" :.-#•|="):          # value agli line me
                num = _digits_from(lines[i + 1]) if i + 1 < len(lines) else None
            if num:
                found.append((5, i, num))
        # 2) strict 12-digit numbers + context score
        for mm in _UTR_NUM.finditer(line):
            num = re.sub(r"\D", "", mm.group(0))
            if len(num) != 12:
                continue
            score = 0
            ctx = [line[:mm.start()], lines[i - 1] if i else ""]      # same line (before number) + previous line
            for n, c in enumerate(ctx):
                w = 2 - n                        # same line counts more than previous line
                if _KEY_STRONG.search(c):
                    score = max(score, 3 + w)
                elif _KEY_WEAK.search(c):
                    score = max(score, 1 + w)
            if score == 0 and re.fullmatch(r"91[6-9]\d{9}", num):   # looks like +91 phone number
                continue
            found.append((score, i, num))
    if not found:
        return None
    uniq = {n for _, _, n in found}
    best = max(found, key=lambda t: (t[0], -t[1]))
    if best[0] == 0 and len(uniq) > 1:           # many random 12-digit numbers, no label -> don't guess
        return None
    return best[0], best[2]


async def _ocr_space(data: bytes, engine: str) -> str:
    form = aiohttp.FormData()
    form.add_field("apikey", get_s("ocr_key") or "helloworld")
    form.add_field("language", "eng")
    form.add_field("OCREngine", engine)
    form.add_field("scale", "true")
    form.add_field("detectOrientation", "true")
    form.add_field("file", data, filename="shot.jpg", content_type="image/jpeg")
    async with http().post("https://api.ocr.space/parse/image", data=form,
                           timeout=aiohttp.ClientTimeout(total=25)) as r:
        j = await r.json(content_type=None)
    if j.get("IsErroredOnProcessing"):
        raise RuntimeError(str(j.get("ErrorMessage"))[:150])
    return "\n".join(p.get("ParsedText", "") for p in j.get("ParsedResults") or [])


async def _gemini_utr(data: bytes):
    """Optional: Google Gemini vision (free key: aistudio.google.com/apikey). Sirf key set ho tab chalta hai."""
    key = get_s("gemini_key").strip()
    if not key:
        return None
    body = {"contents": [{"parts": [
        {"text": "This is an Indian UPI payment screenshot. Reply with ONLY the 12-digit UTR / UPI Ref No / "
                 "RRN / transaction reference number shown in it (digits only, no spaces). "
                 "If there is no such 12-digit number reply NONE."},
        {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(data).decode()}}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 40}}
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"
    async with http().post(url, json=body, headers={"x-goog-api-key": key},
                           timeout=aiohttp.ClientTimeout(total=25)) as r:
        j = await r.json(content_type=None)
    txt = "".join(p.get("text", "") for p in (j["candidates"][0]["content"].get("parts") or []))
    mm = re.search(r"(?<!\d)\d{12}(?!\d)", re.sub(r"(?<=\d)[ \-](?=\d)", "", txt))
    return mm.group(0) if mm else None


def _local_ocr(data: bytes) -> str:
    import io
    import pytesseract                           # optional (needs tesseract installed on host)
    from PIL import Image
    return pytesseract.image_to_string(Image.open(io.BytesIO(data)), config="--psm 6")


def _shrink(data: bytes) -> bytes:
    if len(data) < 900_000:
        return data
    import io
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGB")
    out = io.BytesIO()
    im.save(out, "JPEG", quality=70)
    return out.getvalue()


def _prep_variants(data: bytes) -> dict:
    """Same screenshot ke kai versions: dark-mode invert, bada (upscale), top-crop, black/white."""
    import io
    from PIL import Image, ImageOps, ImageFilter
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    g = ImageOps.grayscale(im)
    mean = sum(i * c for i, c in enumerate(g.histogram())) / max(1, g.width * g.height)

    def jpg(img):
        for qual in (90, 75, 60, 45):
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "JPEG", quality=qual)
            if buf.tell() <= 950_000:
                break
        return buf.getvalue()

    def big(img):
        k = min(3.0, max(1.0, 1600 / img.width))
        if k > 1.05:
            img = img.resize((int(img.width * k), int(img.height * k)), Image.LANCZOS)
        return img

    def enhance(img, invert):
        img = big(ImageOps.autocontrast(img, cutoff=1))
        if invert:
            img = ImageOps.invert(img)
        return img.filter(ImageFilter.SHARPEN)

    dark = mean < 110
    out = {"enh": jpg(enhance(g, dark)), "alt": jpg(enhance(g, not dark))}
    if im.height / max(1, im.width) > 1.6:                       # lamba screenshot -> upar ka hissa bada karke
        out["top"] = jpg(enhance(g.crop((0, 0, g.width, int(g.height * 0.55))), dark))
    out["bw"] = jpg(enhance(g, dark).point(lambda p: 255 if p > 150 else 0))
    return out


_HINT_NUMISH = re.compile(r"[0-9OoQDIl|!SsBZz\- ]+")


def _text_hint(text):
    """UTR nahi mila to OCR text dekh kar andaza: 'empty' (kuch padha nahi) / 'misread' (label hai par digits 12 nahi) / 'none'."""
    t = (text or "").strip()
    if len(re.sub(r"\s", "", t)) < 8:
        return "empty"
    for line in t.replace("\r", "\n").split("\n"):
        for km in _KEY_STRONG.finditer(line):
            rest = _LEAD_NOISE.sub("", line[km.end():])
            mm = _HINT_NUMISH.match(rest)
            if mm and sum(ch.isdigit() for ch in mm.group(0)) >= 6:
                return "misread"
    nums = {re.sub(r"\D", "", m.group(0)) for m in _UTR_NUM.finditer(t)}
    if len(nums) > 1:                             # kai 12-digit number, koi label nahi -> bot guess nahi karta
        return "multiple"
    return "none"


# reason code -> (english, hindi). Ye lines user ko "utr not verified" ke neeche dikhti hain.
UTR_FAIL_REASONS = {
    "download": ("could not download the screenshot from telegram.",
                 "टेलीग्राम से स्क्रीनशॉट डाउनलोड नहीं हो पाया।"),
    "ocr_down": ("our screenshot reader is busy / not responding right now (this is not your mistake).",
                 "हमारा स्क्रीनशॉट रीडर अभी busy है / जवाब नहीं दे रहा (इसमें आपकी गलती नहीं है)।"),
    "no_text": ("no readable text found - the screenshot is blurry, too small or cropped.",
                "स्क्रीनशॉट में टेक्स्ट पढ़ने लायक नहीं मिला - फोटो धुंधली, छोटी या कटी हुई है।"),
    "misread": ("utr / ref no is there but its digits were not read clearly (it must be exactly 12 digits).",
                "UTR / Ref No दिख रहा है पर उसके अंक साफ़ नहीं पढ़े गए (ठीक 12 अंक होने चाहिए)।"),
    "multiple": ("more than one 12-digit number found, so the bot is not sure which one is the utr.",
                 "एक से ज़्यादा 12 अंकों के नंबर मिले, इसलिए बॉट तय नहीं कर पाया कि UTR कौन सा है।"),
    "not_found": ("no 12-digit utr / ref no found in this screenshot - it may be cropped or hidden.",
                  "इस स्क्रीनशॉट में 12 अंकों का UTR / Ref No नहीं मिला - शायद वह कटा हुआ या छुपा हुआ है।"),
}


def utr_fail_text(code):
    en, hi = UTR_FAIL_REASONS.get(code) or UTR_FAIL_REASONS["not_found"]
    return (
        "❌ <b>utr not auto-verified</b>\n"
        "❌ <b>UTR ऑटो वेरिफाई नहीं हुआ</b>\n\n"
        f"🔎 <b>reason:</b> {en}\n"
        f"🔎 <b>कारण:</b> {hi}\n\n"
        "👉 <b>what to do / अब क्या करें:</b>\n"
        "1️⃣ send the <b>payment screenshot</b> again - full & clear, utr / ref no must be visible.\n"
        "    पेमेंट का <b>पूरा और साफ़ स्क्रीनशॉट</b> फिर से भेजें - UTR / Ref No दिखना चाहिए।\n"
        "2️⃣ or type the <b>12-digit utr number</b> here manually (numbers only).\n"
        "    या <b>12 अंकों का UTR नंबर</b> यहाँ खुद टाइप करके भेजें (सिर्फ़ नंबर)।\n\n"
        "ℹ️ utr = <b>12-digit</b> number, find it in payment history → open payment → <i>UTR / UPI Ref No / Ref. No</i>.\n"
        "ℹ️ UTR = <b>12 अंकों</b> का नंबर, पेमेंट हिस्ट्री → पेमेंट खोलें → <i>UTR / UPI Ref No / Ref. No</i>।")


async def detect_utr(file_id: str):
    """Download screenshot, try every ocr route. Returns (utr, None) on success or (None, reason_code) on failure."""
    try:
        buf = await bot.download(file_id)
        raw = buf.read()
        data = _shrink(raw)
    except Exception as e:
        log.warning("shot download fail: %s", e)
        return None, "download"
    try:
        var = await asyncio.to_thread(_prep_variants, raw)
    except Exception as e:
        log.warning("shot prep fail: %s", e)
        var = {}
    var["orig"] = data
    pool, t0, ocr_fail = {}, time.time(), 0       # pool: utr -> votes (bina label wale)
    diag = {"ok": 0, "empty": 0, "misread": 0, "multiple": 0, "none": 0}
    errs = []

    async def one(name, eng):
        """-> ('utr', v) pakka | ('text', t) | None (skip / fail)"""
        nonlocal ocr_fail
        try:
            if name == "gemini":
                u = await _gemini_utr(var.get("enh") or data)
                if get_s("gemini_key").strip():      # key hi nahi to gemini chala hi nahi
                    diag["ok"] += 1
                return ("utr", u) if u else None
            if name == "local":
                if not var.get(eng):
                    return None
                return ("text", await asyncio.to_thread(_local_ocr, var[eng]))
            if name not in var or ocr_fail >= 3:
                return None
            return ("text", await _ocr_space(var[name], eng))
        except ImportError:
            return None
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if name not in ("local", "gemini"):    # gemini/local ki galti se ocr.space band na ho
                ocr_fail += 1
            errs.append(f"{name}/{eng}: {str(e)[:120]}")
            log.warning("ocr %s/%s fail: %s", name, eng, e)
            return None

    def take(res):
        """ek ocr nateeja process karo; pakka UTR mile to wahi return."""
        if not res:
            return None
        kind, val = res
        if kind == "utr":
            return val
        diag["ok"] += 1
        r = extract_utr_scored(val)
        if r and r[0] >= 3:                       # label ke saath mila -> pakka
            return r[1]
        if r:
            pool[r[1]] = pool.get(r[1], 0) + 1
        else:
            diag[_text_hint(val)] += 1
        return None

    async def stage(items):
        """items ek saath chalte hain; pehla pakka UTR milte hi baaki cancel (tez)."""
        pending = {asyncio.create_task(one(n, e)) for n, e in items}
        try:
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    try:
                        res = t.result()
                    except Exception:
                        res = None
                    u = take(res)
                    if u:
                        return u
        finally:
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        return None
    for items in ((("local", "enh"), ("orig", "2"), ("gemini", "")),
                  (("enh", "2"), ("alt", "2")),
                  (("top", "2"), ("orig", "1")),
                  (("enh", "1"), ("bw", "2"), ("local", "alt"))):
        if time.time() - t0 > 70:
            break
        u = await stage(items)
        if u:
            return u, None
    if len(pool) == 1:                            # bina label, par sirf ek hi 12-digit number mila
        return next(iter(pool)), None
    reason = None
    if pool:
        top = sorted(pool.items(), key=lambda kv: -kv[1])
        if top[0][1] > top[1][1]:
            return top[0][0], None
        reason = "multiple"
    if reason is None:
        if diag["ok"] == 0:
            reason = "ocr_down"                   # koi bhi ocr chala hi nahi (key/limit/timeout/network)
        elif diag["misread"]:
            reason = "misread"
        elif diag["multiple"]:
            reason = "multiple"
        elif diag["empty"] and not diag["none"]:
            reason = "no_text"
        else:
            reason = "not_found"
    log.warning("utr not verified: reason=%s diag=%s errs=%s", reason, diag, errs)
    return None, reason


def utr_taken(utr) -> bool:
    return q("SELECT 1 FROM manual_payments WHERE utr=? AND status IN ('pending','approved')", (utr,), one=True) is not None


async def submit_manual(m: Message, state: FSMContext, d: dict, utr: str, via: str = "typed"):
    """Save the manual payment and send it to admins for approval (same as before)."""
    mid = ex("""INSERT INTO manual_payments(user_id,kind,product_id,coupon_id,amount,utr,photo,status,chat_id,ts)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
             (m.from_user.id, d["kind"], d["pid"], d["cid"], d["amount"], utr,
              d["photo"], "pending", m.chat.id, int(time.time()))).lastrowid
    ex("UPDATE manual_payments SET via=?, slot=? WHERE id=?", (via, int(d.get("slot") or 1), mid))
    await state.clear()
    if d.get("qr_msg"):                              # kaam ho gaya -> purana QR page + buttons hata do
        try:
            await bot.delete_message(m.chat.id, d["qr_msg"])
        except Exception:
            pass
    bg(log_manual_new(mid))
    sr = support_row()
    if d["kind"] == "wallet":
        nxt_en, nxt_hi = ("your wallet balance will be added after admin approval.",
                          "एडमिन के अप्रूव करने के बाद आपके वॉलेट में बैलेंस जुड़ जाएगा।")
    else:
        pr_ = prod(d["pid"])
        if pr_ and pr_["group_id"]:
            nxt_en, nxt_hi = ("after admin approves, you will get your private channel link.",
                              "एडमिन के अप्रूव करने के बाद आपको प्राइवेट चैनल का लिंक मिल जाएगा।")
        else:
            nxt_en, nxt_hi = ("after admin approves, your purchase will be delivered to you.",
                              "एडमिन के अप्रूव करने के बाद आपका प्रोडक्ट आपको मिल जाएगा।")
    if via == "auto":
        head = ("✅ <b>your utr is verified and sent to admin</b>\n"
                "✅ <b>आपका UTR वेरिफाई हो गया है और एडमिन को भेज दिया गया है</b>")
    else:
        head = ("✅ <b>your utr is received and sent to admin</b>\n"
                "✅ <b>आपका UTR मिल गया है और एडमिन को भेज दिया गया है</b>")
    await say(m.chat.id, f"{head}\n\n🔢 utr: <code>{esc(utr)}</code> • payment #{mid}\n\n"
                         f"⏳ {nxt_en}\n⏳ {nxt_hi}", kb(sr) if sr else None)
    mp = q("SELECT * FROM manual_payments WHERE id=?", (mid,), one=True)
    for a in all_admin_ids():
        if has(a, "payments"):
            await send_mp_card(a, mp)


def utr_fail_markup():
    rows = []
    hb = utr_help_btn()
    if hb:
        rows.append([hb])
    sr = support_row()
    if sr:
        rows.append(sr)
    rows.append([B("❌ cancel", "mx", "danger")])
    return kb(*rows)


_shot_busy = set()
_WAIT_STEPS = (("reading your screenshot...", "स्क्रीनशॉट पढ़ा जा रहा है..."),
               ("finding the utr / ref no...", "UTR / Ref No ढूँढा जा रहा है..."),
               ("checking the details...", "डिटेल्स चेक हो रही हैं..."),
               ("almost done...", "बस थोड़ा और..."))


def _wait_text(sec: int, i: int) -> str:
    n = 10
    pos = i % (n + 3)
    bar = "".join("▰" if 0 <= (k - (pos - 3)) < 3 else "▱" for k in range(n))     # chalta hua block
    en, hi = _WAIT_STEPS[min(len(_WAIT_STEPS) - 1, sec // 6)]
    return (f"{'🔍' if i % 2 == 0 else '🔎'} <b>verifying your utr / transaction id</b>\n"
            f"<b>आपका UTR / ट्रांजैक्शन ID वेरिफाई हो रहा है</b>\n\n"
            f"{bar}  ⏱ {sec}s\n\n"
            f"⏳ {en}\n⏳ {hi}\n\n"
            "this can take up to a minute - please don't close the chat.\n"
            "1 मिनट तक लग सकता है - कृपया चैट बंद न करें।")


async def _animate_wait(msg):
    """'verifying' message ko chalta hua (progress bar + seconds) rakho, taaki user ko lage bot kaam kar raha hai."""
    t0, i = time.time(), 0
    try:
        while True:
            await asyncio.sleep(1.5)
            i += 1
            try:
                await msg.edit_text(sc(_wait_text(int(time.time() - t0), i)))
            except Exception as e:
                ra = getattr(e, "retry_after", None)
                if ra:
                    await asyncio.sleep(min(ra, 5))
    except asyncio.CancelledError:
        pass


async def process_shot(m: Message, state: FSMContext):
    uid = m.from_user.id
    if uid in _shot_busy:                        # 2 screenshots sent together -> don't submit twice
        return
    _shot_busy.add(uid)
    try:
        await _process_shot(m, state)
    finally:
        _shot_busy.discard(uid)


async def _process_shot(m: Message, state: FSMContext):
    d = await state.get_data()
    photo = m.photo[-1].file_id
    await state.update_data(photo=photo)
    d["photo"] = photo
    typed = d.get("utr")                         # user typed utr before the screenshot
    if typed:
        if utr_taken(typed):
            await state.update_data(utr=None)
            return await show(m, "❌ this utr was already submitted. send the correct utr:", utr_fail_markup())
        return await submit_manual(m, state, d, typed, "typed")
    if get_s("auto_utr") != "1":
        await state.set_state(US.utr)
        return await say(m.chat.id, "📸 screenshot received.\n\nnow send the <b>12-digit utr / transaction id</b> (numbers only):",
                         utr_fail_markup())
    wait = await say(m.chat.id, _wait_text(0, 0))
    anim = asyncio.create_task(_animate_wait(wait)) if wait else None
    try:
        utr, fail_reason = await detect_utr(photo)
    finally:
        if anim:
            anim.cancel()
            await asyncio.gather(anim, return_exceptions=True)

    async def reply(text, markup=None):
        try:
            if wait:
                r = await wait.edit_text(sc(text), reply_markup=markup)
                if markup:
                    track(wait.chat.id, wait.message_id)
                return r
        except Exception:
            pass
        await say(m.chat.id, text, markup)

    if not utr:
        await state.set_state(US.utr)
        return await reply(utr_fail_text(fail_reason), utr_fail_markup())
    if utr_taken(utr):
        await state.set_state(US.utr)
        return await reply(f"❌ utr <code>{esc(utr)}</code> was already submitted.\n\n"
                           "if this is a mistake, send the correct 12-digit utr or contact support.", utr_fail_markup())
    try:
        if wait:
            await wait.edit_text(sc(f"✅ utr verified: <code>{esc(utr)}</code>\n✅ UTR वेरिफाई हो गया"))
    except Exception:
        pass
    await submit_manual(m, state, d, utr, "auto")


@user.message(US.shot, F.photo)
async def got_shot(m: Message, state: FSMContext):
    await process_shot(m, state)


@user.message(US.utr, F.photo)
async def got_shot_again(m: Message, state: FSMContext):
    await process_shot(m, state)                 # user sent a clearer screenshot


@user.message(US.utr)
async def got_utr(m: Message, state: FSMContext):
    txt = re.sub(r"[\s\-]", "", (m.text or ""))
    if not re.fullmatch(r"\d{12}", txt):
        return await show(m, "❌ send a valid <b>12-digit</b> utr / transaction id (numbers only):", utr_fail_markup())
    if utr_taken(txt):
        return await show(m, "❌ this utr was already submitted. send the correct utr:", utr_fail_markup())
    d = await state.get_data()
    if not d.get("photo"):
        return await show(m, "📸 please send the payment screenshot first.", kb([B("❌ cancel", "mx", "danger")]))
    await submit_manual(m, state, d, txt, "typed")


@user.message(US.shot)
async def need_shot(m: Message, state: FSMContext):
    txt = re.sub(r"[\s\-]", "", (m.text or ""))
    if re.fullmatch(r"\d{12}", txt):             # utr typed first -> still need the screenshot
        await state.update_data(utr=txt)
        return await show(m, "✅ utr saved.\n\nnow send the payment <b>screenshot</b> 📸",
                          kb([B("❌ cancel", "mx", "danger")]))
    sr = support_row()
    await show(m, "📸 please send the payment <b>screenshot</b> as a photo:",
               kb([B("❌ cancel", "mx", "danger")] + (sr or [])))


@user.callback_query(F.data == "uh")
async def c_utr_help(c: CallbackQuery):
    text = get_s("utr_help_text").strip() or UTR_HELP_DEFAULT
    if text is not UTR_HELP_DEFAULT:
        text = "ℹ️ " + esc(text)
    sr = support_row()
    await c.message.answer(sc(text), reply_markup=kb([B("✅ got it", "uhx", "success")] + (sr or [])))
    await c.answer()


@user.callback_query(F.data == "uhx")
async def c_utr_help_close(c: CallbackQuery):
    try:
        await c.message.delete()
    except Exception:
        pass
    await c.answer()


_pdn_last = {}


@user.callback_query(F.data == "pdn")
async def c_payment_done(c: CallbackQuery):
    """'Payment done' optional hai - bas qr description / next-step message bhejta hai."""
    uid, now = c.from_user.id, time.time()
    await c.answer()
    if now - _pdn_last.get(uid, 0) < 5:          # baar baar dabane par ignore
        return
    _pdn_last[uid] = now
    desc = get_s("manual_desc").strip()
    text = esc(desc) if desc else ("📸 send your payment <b>screenshot</b> here.\n"
                                   "utr / transaction id is detected automatically ✅")
    await say(c.message.chat.id, text)


@user.callback_query(F.data == "qnw")
async def c_qr_not_working(c: CallbackQuery, state: FSMContext):
    uid = c.from_user.id
    d = await state.get_data()
    if "kind" not in d or "amount" not in d:
        return await c.answer(sc("session expired, please start the payment again"), show_alert=True)
    other = 2 if int(d.get("slot") or 1) == 1 else 1
    if not slot_ok(other):
        return await c.answer(sc("another qr is not available, please contact support"), show_alert=True)
    if uid in _qr_busy:
        return await c.answer(sc("⏳ your qr is being prepared, please wait..."))
    _qr_busy.add(uid)
    await c.answer()
    chat_id = c.message.chat.id
    try:
        await c.message.delete()
    except Exception:
        pass
    loader = QRLoader(chat_id, title="🔄 2ND FRESH QR GENERATING…",
                      steps=["🧹 closing the old qr", "♻️ creating your 2nd fresh qr",
                             "🔐 securing your payment", "⚡ almost ready, hold on"])
    await loader.start()
    try:
        await start_manual(uid, chat_id, d["amount"], d["kind"], d["pid"], d["cid"], state, force_slot=other)
        if d.get("utr"):                         # user ne pehle utr type kiya tha to wo na khoye
            await state.update_data(utr=d["utr"])
    finally:
        await loader.stop()
        _qr_busy.discard(uid)


@user.callback_query(F.data == "mx")
async def c_mx(c: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await c.message.delete()
    except Exception:
        pass
    await c.answer(sc("cancelled"))


# ----- private group: only the buyer can join, link dies after first join -----
@user.chat_join_request()
async def on_join_request(req: ChatJoinRequest):
    plist = q("SELECT id FROM products WHERE group_id=?", (req.chat.id,))
    if not plist:
        return                                   # not one of our product groups
    uid = req.from_user.id
    used_link = req.invite_link.invite_link if req.invite_link else ""
    inv = q("SELECT * FROM invites WHERE link=?", (used_link,), one=True) if used_link else None
    try:
        if inv:                                  # our one-time link: only the user it was made for
            if (inv["user_id"] == uid and inv["used"] == 0 and inv["chat_id"] == req.chat.id
                    and not is_kicked(uid, inv["product_id"])):
                await req.approve()
                ex("UPDATE invites SET used=1 WHERE link=?", (used_link,))
                try:
                    await bot.revoke_chat_invite_link(req.chat.id, used_link)
                except Exception:
                    pass
                await say(uid, "✅ you are in! welcome to the private group.")
            else:
                await req.decline()
            return
        ok = is_admin(uid) or any(owned(uid, p["id"]) for p in plist)      # owned() = kicked users ko False
        if ok:
            await req.approve()
        else:
            await req.decline()
    except Exception as e:
        log.warning("join request error: %s", e)


@user.chat_member()
async def on_member_update(ev: ChatMemberUpdated):
    """Seedhe (my purchases) link se koi join kare: buyer ho to link band, doosra ho to turant remove."""
    try:
        link = ev.invite_link.invite_link if ev.invite_link else ""
        if not link:
            return
        row = q("SELECT * FROM direct_links WHERE link=?", (link,), one=True)
        if not row:
            return                                   # hamara direct link nahi
        if ev.new_chat_member.status not in ("member", "restricted"):
            return
        if ev.old_chat_member.status in ("member", "administrator", "creator", "restricted"):
            return
        uid = ev.new_chat_member.user.id
        ex("UPDATE direct_links SET used=1 WHERE link=?", (link,))
        try:
            await bot.revoke_chat_invite_link(row["chat_id"], link)
        except Exception:
            pass
        if is_admin(uid) or (not is_kicked(uid, row["product_id"])
                             and (uid == row["user_id"] or owned(uid, row["product_id"]))):
            return                                   # asli buyer (ya doosra buyer / admin) -> ok
        await bot.ban_chat_member(row["chat_id"], uid)
        await bot.unban_chat_member(row["chat_id"], uid, only_if_banned=True)     # remove, par future me buy kar sake
        log.warning("direct link of %s used by %s -> removed", row["user_id"], uid)
    except Exception as e:
        log.warning("member update error: %s", e)


# ====================================================================
#                              ADMIN SIDE
# ====================================================================
adm = Router()


def _cb_ok(c: CallbackQuery) -> bool:
    uid = c.from_user.id
    if not is_admin(uid):
        return False
    perm = perm_for(c.data or "")
    if perm == "owner":
        return is_owner(uid)
    return perm is None or has(uid, perm)


adm.message.filter(lambda m: bool(m.from_user) and is_admin(m.from_user.id))
adm.callback_query.filter(_cb_ok)


@adm.message(Command("send_product_link"), lambda m: is_owner(m.from_user.id))
async def cmd_send_product_link(m: Message, command: CommandObject, state: FSMContext):
    """/send_product_link  |  /send_product_link <user id>  |  user id wale message par reply."""
    await state.clear()
    r, src = m.reply_to_message, (command.args or "")
    if not src and r:
        fwd = getattr(getattr(r, "forward_origin", None), "sender_user", None)
        src = r.text or r.caption or (str(fwd.id) if fwd else "")
    found = re.search(r"(?<![-\d])\d{5,15}(?!\d)", src)
    if found and q("SELECT 1 FROM users WHERE id=?", (int(found.group()),), one=True):
        return await sc_list(m, int(found.group()))
    await state.set_state(AS.sc_uid)
    await show(m, ("❌ user id database me nahi mili.\n\n" if src else "") + "send the <b>user id</b>:", CP_CANCEL())


class AS(StatesGroup):
    name = State()
    price = State()
    mrp = State()
    stars = State()
    desc = State()
    collect = State()
    field = State()
    setting = State()
    c_code = State()
    c_pct = State()
    c_max = State()
    bc = State()
    adm_add = State()
    restore = State()
    pg_desc = State()
    pg_btn = State()
    u_search = State()
    dm = State()
    c_dur = State()
    c_spec = State()
    kick_uid = State()
    kick_reply = State()
    wf_uid = State()
    wf_amt = State()
    sc_uid = State()


def admin_kb(uid):
    btns = []

    def add(perm, text, cb, style="primary"):
        if has(uid, perm):
            btns.append(B(text, cb, style))
    pend = q("SELECT COUNT(*) n FROM manual_payments WHERE status='pending'", one=True)["n"]
    add("users", "👥 users", "x_users")
    add("users", "🚫 kick user", "x_kick", "danger")
    add("reports", "📊 daily report", "x_rep:0", "success")
    add("reports", "📈 sales graph", "x_graph:30", "success")
    add("coupons", "🎟 coupons", "x_coupons")
    add("products", "➕ add product", "x_pnew", "success")
    add("products", "📦 manage products", "x_prods")
    add("payments", f"🧾 manual payments ({pend})", "x_mpend", "success" if pend else "primary")
    add("settings", "💳 payment settings", "x_pay", "danger")
    add("settings", f"⭐ stars payment: {tick(get_s('stars_on'))}", "x_tog:stars_on:m",
        "success" if get_s("stars_on") == "1" else "danger")
    add("settings", "⚙️ settings", "x_settings")
    add("broadcast", "📢 broadcast", "x_bc")
    if is_owner(uid):
        btns.append(B("💰 add fund / channel", "x_wf", "success"))
        btns.append(B("👮 admins", "x_adm", "danger"))
        btns.append(B("💾 backup / restore", "x_bk", "success"))
    return InlineKeyboardMarkup(inline_keyboard=[btns[i:i + 2] for i in range(0, len(btns), 2)])


def BACK():
    return kb([B("🔙 admin menu", "x_menu", "danger")])


@adm.message(F.text == T["admin"])
async def btn_admin(m: Message, state: FSMContext):
    await state.clear()
    await show(m, "🛠 <b>admin panel</b>", admin_kb(m.from_user.id))


async def _card_row(m: Message):
    r = m.reply_to_message
    if not r:
        return None
    return q("SELECT mp_id FROM mp_cards WHERE chat_id=? AND message_id=?", (m.chat.id, r.message_id), one=True)


async def card_reply_filter(m: Message) -> bool:
    return (await _card_row(m)) is not None


SUPPORT_NOTE = ("💬 <b>अपनी बात आप support में कह सकते हैं।</b>\n"
                "you can share your concern with support using the button below. 👇")


_bk_task = None
_bk_last = 0.0


def schedule_backup():
    """Admin reply jaise important data badalne ke baad ~2 min me backup bhej do (redeploy me data na jaye).
    Backup channel set ho to har 5 min me max 1, warna owners ko 30 min me max 1."""
    global _bk_task
    if _bk_task and not _bk_task.done():
        return

    async def _run():
        global _bk_last
        await asyncio.sleep(120)
        ch = log_target("backup_channel")
        gap = 300 if ch is not None else 1800
        if time.time() - _bk_last < gap:
            return
        _bk_last = time.time()
        try:
            note = f"🕒 backup after admin reply • {ist(time.time())}"
            if ch is not None:
                await send_backup(ch, note)
            else:
                for oid in OWNER_IDS:
                    await send_backup(oid, note)
        except Exception as e:
            log.warning("quick backup fail: %s", e)
    _bk_task = asyncio.create_task(_run())


@adm.message(F.reply_to_message, card_reply_filter)
async def admin_reply_to_user(m: Message):
    """Admin payment card / screenshot par swipe-reply kare (pending, approved ya rejected - kabhi bhi) ->
    message user ko jata hai. Us payment ka screenshot user ko pehli reply ke saath ek baar jata hai.
    Har reply database me save hoti hai (backup me jati hai)."""
    row = await _card_row(m)
    mp = q("SELECT * FROM manual_payments WHERE id=?", (row["mp_id"],), one=True) if row else None
    if not mp:
        return
    uid = mp["user_id"]
    sr = support_btn_row("primary")
    markup = kb(sr) if sr else None
    head = sc(f"📩 <b>message from admin</b> • payment #{mp['id']}")
    note = sc(SUPPORT_NOTE)
    kind = "text" if m.text else "media"
    file_id = ""
    if m.photo:
        file_id = m.photo[-1].file_id
        kind = "photo"
    else:
        for att in ("voice", "video", "document", "audio", "animation", "video_note", "sticker"):
            obj = getattr(m, att, None)
            if obj:
                file_id = getattr(obj, "file_id", "") or ""
                kind = att
                break
    body = m.text or m.caption or ""
    shot_now = 0
    delivered = 1
    try:
        if not mp["shot_sent"] and mp["photo"]:          # payment screenshot sirf ek baar user ko
            try:
                st = {"approved": "✅ approved", "rejected": "❌ rejected"}.get(mp["status"], "⏳ pending")
                await bot.send_photo(uid, mp["photo"], caption=sc(
                    f"🧾 <b>your payment screenshot</b> • payment #{mp['id']}\n"
                    f"💰 {inr(mp['amount'])} • 🔢 utr: <code>{esc(mp['utr'])}</code>\n{st}"))
                shot_now = 1
            except Exception as e:
                log.warning("shot to user fail %s: %s", uid, e)
        if m.text:
            await bot.send_message(uid, f"{head}\n\n{esc(m.text[:3000])}\n\n{note}", reply_markup=markup)
        else:                                   # photo / voice / file etc: copy it, then the support note
            await bot.copy_message(uid, m.chat.id, m.message_id)
            await bot.send_message(uid, f"{head}\n\n{note}", reply_markup=markup)
    except Exception as e:
        log.warning("admin reply fail %s: %s", uid, e)
        delivered = 0
    if shot_now:
        ex("UPDATE manual_payments SET shot_sent=1 WHERE id=?", (mp["id"],))
    ex("INSERT INTO admin_replies(mp_id,user_id,admin_id,kind,text,file_id,shot,delivered,ts) VALUES(?,?,?,?,?,?,?,?,?)",
       (mp["id"], uid, m.from_user.id, kind, body[:3000], file_id, shot_now, delivered, int(time.time())))
    schedule_backup()
    if not delivered:
        return await m.answer(sc("❌ could not deliver (the user may have blocked the bot). reply is saved."))
    extra = " + screenshot" if shot_now else ""
    await m.answer(sc(f"✅ sent to user {uid} (payment #{mp['id']}){extra}"))


@adm.message(Command("linkgroup"))
async def cmd_linkgroup(m: Message, command: CommandObject):
    """Send inside the private group:  /linkgroup <product_id>"""
    if m.chat.type not in ("group", "supergroup"):
        return await m.answer(sc("use this command inside the private group (send as yourself, not anonymous)."))
    arg = (command.args or "").strip()
    if not arg.isdigit() or not prod(int(arg)):
        return await m.answer(sc("usage: /linkgroup <product_id>"))
    ex("UPDATE products SET group_id=? WHERE id=?", (m.chat.id, int(arg)))
    await m.answer(sc(f"✅ this group is now linked to product #{arg}. buyers get a join link; others are declined."))


@adm.callback_query(F.data.in_({"x_menu", "x_cancel"}))
async def x_menu(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(c, "🛠 <b>admin panel</b>", admin_kb(c.from_user.id))
    await c.answer()


# ----- backup / restore (owner only) -----
def _make_backup() -> str:
    return _make_backup_to(os.path.join(tempfile.gettempdir(), time.strftime("backup_%Y%m%d_%H%M%S.db")))


def _make_backup_to(path: str) -> str:
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return path


_CRED_KEYS = (("ocr_key", "OCR key"), ("gemini_key", "Gemini API key"),
              ("referral_bonus", "Refer & Earn (Rs)"), ("preview_ttl", "Preview auto-delete (sec)"))


def _cred_show(k, v):
    return mask(v) if k in ("ocr_key", "gemini_key") else (v or "not set")


def creds_snapshot() -> dict:
    return {k: get_s(k) for k, _ in _CRED_KEYS}


def creds_summary() -> str:
    """Backup caption: abhi ki values. Pichhle backup ke baad koi credential add / badla ho to 'added' / 'updated' likha aata hai."""
    try:
        old = json.loads(get_s("bk_last") or "{}")
    except Exception:
        old = {}
    lines = []
    for k, label in _CRED_KEYS:
        v = get_s(k)
        now = _cred_show(k, v)
        if old and k in old and old[k] != v:
            if not old[k]:
                lines.append(f"➕ {sc(label)}: {now}  ({sc('added')})")
            else:
                lines.append(f"🔄 {sc(label)}: {now}  ({sc('updated')}, {sc('was')}: {_cred_show(k, old[k])})")
        elif not v and k in ("ocr_key", "gemini_key"):
            lines.append(f"⚠️ {sc(label)}: {sc('not set')}")
        else:
            lines.append(f"✅ {sc(label)}: {now}")
    return "\n".join(lines)


async def send_backup(chat_id, note="💾 backup"):
    path = await asyncio.to_thread(_make_backup)
    try:
        cap = sc(note) + "\n\n" + sc("🔑 settings in this backup") + "\n" + creds_summary()
        await bot.send_document(chat_id, FSInputFile(path), caption=cap[:1024], parse_mode=None)
        set_s("bk_last", json.dumps(creds_snapshot()))      # agle backup me 'updated' isi se dikhega
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _restore_db(path: str):
    with open(path, "rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise ValueError("ye valid database file nahi hai")
    chk = sqlite3.connect(path)
    try:
        if chk.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("file kharab hai")
        names = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "products"} <= names:
            raise ValueError("ye is bot ka backup nahi hai")
        chk.backup(db)          # live connection ke andar hi restore
    finally:
        chk.close()
    init_db()                   # purane backup me naye columns/tables ho to add kar de
    _S.clear()                  # settings cache refresh


# ----- MongoDB permanent storage (restart / redeploy par data wapas apne aap) -----
_mdb = _gfs = None
_synced = -1                      # db.total_changes jab last save hua tha
_sync_lock = asyncio.Lock()
_INSTANCE = uuid.uuid4().hex      # sirf sabse naya chalu bot hi cloud me likh sakta hai


def cloud_load():
    """Start hote hi MongoDB se poora database wapas lao. Connect na ho to bot band (khali db se overwrite na ho)."""
    global _mdb, _gfs, _synced
    if not MONGO_URL:
        log.warning("MONGO_URL set nahi hai - restart par data ud sakta hai!")
        return
    import gridfs
    from pymongo import MongoClient
    _mdb = MongoClient(MONGO_URL, serverSelectionTimeoutMS=20000)["shopbot"]
    _gfs = gridfs.GridFS(_mdb)
    _mdb.meta.update_one({"_id": "owner"}, {"$set": {"id": _INSTANCE}}, upsert=True)
    f = _gfs.find_one({"filename": "bot.db"}, sort=[("uploadDate", -1)])
    if f is None:
        log.info("cloud khali hai - abhi wala database upload hoga")
        return
    path = os.path.join(tempfile.gettempdir(), "cloud_in.db")
    with open(path, "wb") as out:
        out.write(gzip.decompress(f.read()))
    _restore_db(path)
    os.remove(path)
    _synced = db.total_changes
    log.info("data MongoDB se restore ho gaya")


def _cloud_put():
    owner = _mdb.meta.find_one({"_id": "owner"})
    if owner and owner["id"] != _INSTANCE:
        log.warning("dusra naya bot chal raha hai - ye purana instance save nahi karega")
        return False
    path = _make_backup_to(os.path.join(tempfile.gettempdir(), f"cloud_{_INSTANCE}.db"))
    try:
        with open(path, "rb") as f:
            _gfs.put(gzip.compress(f.read()), filename="bot.db")
    finally:
        os.remove(path)
    for old in list(_gfs.find({"filename": "bot.db"}).sort("uploadDate", -1).skip(3)):
        _gfs.delete(old._id)                                  # sirf last 3 copies rakho
    return True


async def cloud_save(force=False):
    global _synced
    if _gfs is None:
        return
    async with _sync_lock:
        n = db.total_changes
        if not force and n == _synced:
            return
        try:
            if await asyncio.to_thread(_cloud_put):
                _synced = n
        except Exception as e:
            log.warning("cloud save fail (dobara try hoga): %s", e)


def _important_sig():
    """Zaroori data ka nishaan - ye badle to jaldi save karo."""
    out = [tuple(q(sql, one=True)) for sql in (
        "SELECT COUNT(*), MAX(id) FROM purchases",
        "SELECT TOTAL(balance) FROM users",
        "SELECT COUNT(*), TOTAL(status='pending') FROM payments")]
    for table in ("products", "settings", "coupons", "admins", "kicked_access"):
        out.append(hash(tuple(tuple(r) for r in q(f"SELECT * FROM {table}"))))
    return out


async def cloud_loop():
    last_sig, last_save = None, 0.0
    while True:
        try:
            sig = _important_sig()
            if sig != last_sig or time.time() - last_save >= CLOUD_SLOW_SEC:
                await cloud_save()
                last_sig, last_save = sig, time.time()
        except Exception as e:
            log.warning("cloud loop: %s", e)
        await asyncio.sleep(CLOUD_SYNC_SEC)


def BK_KB():
    return kb([B("💾 backup now", "x_bk_now", "success")],
              [B("📣 backup channel", "x_bkch", "primary")],
              [B("♻️ restore from file", "x_bk_res", "danger")],
              [B("🔙 admin menu", "x_menu", "danger")])


@adm.callback_query(F.data == "x_bk")
async def x_bk(c: CallbackQuery, state: FSMContext):
    if not is_owner(c.from_user.id):
        return await c.answer("sirf owner", show_alert=True)
    await state.clear()
    n_u = q("SELECT COUNT(*) n FROM users", one=True)["n"]
    n_p = q("SELECT COUNT(*) n FROM products", one=True)["n"]
    await show(c, f"💾 <b>backup / restore</b>\n\n👥 users: {n_u}\n📦 products: {n_p}\n"
                  f"📣 backup channel: <code>{esc(get_s('backup_channel') or 'not set')}</code>\n\n"
                  "redeploy se <b>pehle</b> backup lo, redeploy ke <b>baad</b> restore karo.", BK_KB())
    await c.answer()


@adm.callback_query(F.data == "x_bkch")
async def x_bkch(c: CallbackQuery, state: FSMContext):
    if not is_owner(c.from_user.id):
        return await c.answer("sirf owner", show_alert=True)
    await state.set_state(AS.setting)
    await state.update_data(key="backup_channel")
    await show(c, await now_block(key="backup_channel") + "\n\n📣 <b>backup channel</b>\n\nprivate channel banao, bot ko <b>admin</b> banao (post permission), "
                  "phir channel id (<code>-100...</code>) bhejo ya channel ka koi post forward karo.\n"
                  "har 24 ghante me backup file wahin upload hogi (bot me nahi).\n"
                  "hatane ke liye 0 bhejo.", kb([B("❌ cancel", "x_bk", "danger")]))
    await c.answer()


@adm.callback_query(F.data == "x_bk_now")
async def x_bk_now(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        return await c.answer("sirf owner", show_alert=True)
    await c.answer("backup ban raha hai...")
    ch = log_target("backup_channel")
    try:
        await send_backup(ch if ch is not None else c.from_user.id,
                          f"💾 manual backup • {ist(time.time())}")
    except Exception as e:
        await c.message.answer(sc(f"❌ backup send fail: {e}"))


@adm.callback_query(F.data == "x_bk_res")
async def x_bk_res(c: CallbackQuery, state: FSMContext):
    if not is_owner(c.from_user.id):
        return await c.answer("sirf owner", show_alert=True)
    await state.set_state(AS.restore)
    await show(c, "♻️ <b>restore</b>\n\napni backup <b>.db</b> file yahan bhejo.\n"
                  "⚠️ abhi ka saara data is file se replace ho jayega "
                  "(pehle abhi ka backup tumhe bhej diya jayega).",
               kb([B("❌ cancel", "x_bk", "danger")]))
    await c.answer()


async def do_restore(m: Message, uid: int, document):
    """Backup file se poora data wapas. File me API key khali ho to abhi wali key bani rehti hai."""
    if (document.file_size or 0) > 20 * 1024 * 1024:
        return await m.answer(sc("❌ file 20MB se badi hai."))
    path = os.path.join(tempfile.gettempdir(), "restore_in.db")
    keep = {k: get_s(k) for k in ("ocr_key", "gemini_key", "api_key")}
    try:
        await send_backup(uid, "restore se pehle ka backup (safety)")
        await bot.download(document, destination=path)
        await asyncio.to_thread(_restore_db, path)
        for k, v in keep.items():
            if v and not get_s(k):
                set_s(k, v)
        await cloud_save(force=True)
        keys = "\n".join(f"{label}: {'✅ set' if get_s(k) else '❌ not set'}"
                         for k, label in (("ocr_key", "OCR key"), ("gemini_key", "Gemini key")))
        await m.answer(sc("✅ restore ho gaya. users, products, settings sab wapas aa gaya.\n\n" + keys),
                       reply_markup=admin_kb(uid))
    except Exception as e:
        log.warning("restore fail: %s", e)
        await m.answer(sc(f"❌ restore fail: {e}"))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


@adm.message(AS.restore, F.document)
async def x_bk_file(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id):
        return
    await state.clear()
    await do_restore(m, m.from_user.id, m.document)


@adm.message(StateFilter(None), F.document.file_name.endswith(".db"), F.chat.type == "private")
async def x_bk_forward(m: Message):
    """Owner ne backup file seedhe bheji / forward ki."""
    if not is_owner(m.from_user.id):
        return
    await m.reply("♻️ <b>ye backup restore karna hai?</b>\nabhi ka data is file se replace ho jayega.",
                  reply_markup=kb([B("✅ restore", "x_bk_fwd", "success")], [B("❌ cancel", "x_cancel", "danger")]))


@adm.callback_query(F.data == "x_bk_fwd")
async def x_bk_fwd(c: CallbackQuery):
    src = c.message.reply_to_message
    if not src or not src.document:
        return await c.answer("file nahi mili, dobara bhejo", show_alert=True)
    await c.answer("restore ho raha hai...")
    await c.message.edit_reply_markup(reply_markup=None)      # double click na ho
    await do_restore(c.message, c.from_user.id, src.document)


@adm.message(AS.restore)
async def x_bk_wrong(m: Message):
    await m.answer(sc("⚠️ sirf .db file bhejo, ya cancel dabao."))


async def auto_backup():
    while True:
        ch = log_target("backup_channel")
        hrs = BACKUP_CHANNEL_HOURS if ch is not None else AUTO_BACKUP_HOURS
        if hrs <= 0:
            await asyncio.sleep(3600)
            continue
        await asyncio.sleep(hrs * 3600)
        try:
            empty = (q("SELECT COUNT(*) n FROM users", one=True)["n"] == 0
                     and q("SELECT COUNT(*) n FROM products", one=True)["n"] == 0)
            if empty:       # redeploy ke baad khali db ka backup mat bhejo
                continue
            ch = log_target("backup_channel")
            note = f"🕒 auto backup • {ist(time.time())}"
            if ch is not None:                      # channel set -> sirf channel me
                await send_backup(ch, note)
            else:                                   # channel nahi -> purana tarika (owners)
                for oid in OWNER_IDS:
                    try:
                        await send_backup(oid, note)
                    except Exception as e:
                        log.warning("auto backup fail %s: %s", oid, e)
        except Exception as e:
            log.warning("auto backup error: %s", e)


# ----- users (list / detail / search / personal message) -----
USERS_PER_PAGE = 8
DAY_FMT = "%d %b %Y, %I:%M %p"


def ist(ts, fmt=DAY_FMT):
    """format a unix time in IST (UTC+5:30), whatever the server timezone is."""
    return time.strftime(fmt, time.gmtime(float(ts) + 19800))


def day_range(off=0):
    """(start, end) unix times of an IST day. off=0 today, 1 yesterday ..."""
    now = time.time() + 19800
    start = int(now - now % 86400 - 19800) - int(off) * 86400
    return start, start + 86400


def topups(uid=None, t0=0, t1=4102444800):
    """(sum, count) of approved wallet top-ups (manual + auto)."""
    cut = ORDER_EXPIRY_MIN * 60
    a = " AND user_id=?" if uid else ""
    pa = (uid,) if uid else ()
    m = q("SELECT COALESCE(SUM(amount),0) s, COUNT(*) n FROM manual_payments "
          "WHERE kind='wallet' AND status='approved' AND ts>=? AND ts<?" + a, (t0, t1) + pa, one=True)
    p = q("SELECT COALESCE(SUM(amount),0) s, COUNT(*) n FROM payments "
          "WHERE kind='wallet' AND status='paid' AND expires-?>=? AND expires-?<?" + a,
          (cut, t0, cut, t1) + pa, one=True)
    return float(m["s"]) + float(p["s"]), int(m["n"]) + int(p["n"])


async def users_view(ev, page=0, sort="r"):
    t = q("SELECT COUNT(*) n, COALESCE(SUM(balance),0) b FROM users", one=True)
    rev = q("SELECT COALESCE(SUM(price),0) s, COUNT(DISTINCT user_id) b FROM purchases WHERE price>0", one=True)
    pages = max(1, math.ceil(t["n"] / USERS_PER_PAGE))
    page = min(max(int(page), 0), pages - 1)
    order = "sp DESC, u.joined DESC" if sort == "t" else "u.joined DESC"
    rows = q("SELECT u.*, COALESCE(s.sp,0) sp, COALESCE(s.n,0) pn FROM users u "
             "LEFT JOIN (SELECT user_id, SUM(price) sp, COUNT(*) n FROM purchases GROUP BY user_id) s "
             "ON s.user_id=u.id ORDER BY " + order + " LIMIT ? OFFSET ?",
             (USERS_PER_PAGE, page * USERS_PER_PAGE))
    btns = [[B(f"{(u['name'] or str(u['id']))[:20]} • {inr(u['sp'])} • 🛒{u['pn']}",
               f"x_ud:{u['id']}:{page}:{sort}", "primary")] for u in rows]
    nav = []
    if page > 0:
        nav.append(B("⬅️", f"x_users:{page - 1}:{sort}", "primary"))
    nav.append(B(f"{page + 1}/{pages}", f"x_users:{page}:{sort}", "primary"))
    if page < pages - 1:
        nav.append(B("➡️", f"x_users:{page + 1}:{sort}", "primary"))
    btns.append(nav)
    btns.append([B("🕒 latest users" if sort == "t" else "🔥 top spenders",
                   f"x_users:0:{'r' if sort == 't' else 't'}", "success"),
                 B("🔍 find user", "x_uq", "primary")])
    btns.append([B("📄 export all", "x_export", "success")])
    btns.append([B("🔙 admin menu", "x_menu", "danger")])
    head = (f"👥 <b>users</b>: {t['n']}\n"
            f"💰 total sales: {inr(rev['s'])} • 🛍 buyers: {rev['b']}\n"
            f"👛 total wallet: {inr(t['b'])}\n\n"
            + ("🔥 <b>top spenders</b>" if sort == "t" else "🕒 <b>latest users</b>")
            + " — tap a user to see details 👇")
    await show(ev, head, kb(*btns))


@adm.callback_query(F.data.startswith("x_users"))
async def x_users(c: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = c.data.split(":")
    page = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else 0
    sort = parts[2] if len(parts) > 2 and parts[2] in ("r", "t") else "r"
    await users_view(c, page, sort)
    await c.answer()


async def user_detail(ev, uid, page=0, sort="r"):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    back = kb([B("🔙 users", f"x_users:{page}:{sort}", "danger")])
    if not u:
        return await show(ev, "❌ user not found.", back)
    pur = q("SELECT pu.price, pu.method, pu.ts, p.name pname FROM purchases pu "
            "LEFT JOIN products p ON p.id=pu.product_id WHERE pu.user_id=? ORDER BY pu.ts DESC", (uid,))
    total = sum(float(r["price"] or 0) for r in pur)
    tops, topn = topups(uid)
    bym = {}
    for r in pur:
        bym[r["method"] or "?"] = bym.get(r["method"] or "?", 0.0) + float(r["price"] or 0)
    meth = " • ".join(f"{esc(k)} {inr(v)}" for k, v in sorted(bym.items(), key=lambda kv: -kv[1]))
    un = f"<code>@{esc(u['username'])}</code>" if u["username"] else "—"
    head = (f"👤 <b>{esc(u['name'] or '?')}</b>\n"
            f"🆔 <code>{uid}</code>\n"
            f"🔗 username: {un}\n"
            f"💬 <a href=\"tg://user?id={uid}\">open chat / profile link</a>\n"
            f"📅 joined: {ist(u['joined'] or 0)}\n"
            f"👛 wallet: {inr(u['balance'])} • 👥 referrals: {u['refs']}\n"
            "━━━━━━━━━━━━━━━\n"
            f"🛒 purchases: <b>{len(pur)}</b>\n"
            f"💰 total spent: <b>{inr(total)}</b>\n"
            + (f"💳 by method: {meth}\n" if meth else "")
            + f"👛 wallet top-ups: {inr(tops)} ({topn})\n")
    lines, used = [], len(head)
    for i, r in enumerate(pur):
        line = f"• {esc(r['pname'] or 'deleted product')} — {inr(r['price'])} ({esc(r['method'] or '?')}) • {ist(r['ts'], '%d %b %y')}"
        if used + len(line) + 1 > 3300:
            lines.append(f"… +{len(pur) - i} more")
            break
        lines.append(line)
        used += len(line) + 1
    text = head + ("\n🧾 <b>history</b>\n" + "\n".join(lines) if lines else "\nno purchases yet.")
    rows = []
    if u["username"] and re.fullmatch(r"\w{3,}", u["username"]):
        rows.append([B("💬 open chat", url=f"https://t.me/{u['username']}", style="success")])
    rows.append([B("📨 message via bot", f"x_dm:{uid}", "primary")])
    rows.append([B("🚫 kick user / manage access", f"x_kv:{uid}", "danger")])
    rows.append([B("🔙 users", f"x_users:{page}:{sort}", "danger")])
    await show(ev, text, kb(*rows))


@adm.callback_query(F.data.startswith("x_ud:"))
async def x_ud(c: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = c.data.split(":")
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        return await c.answer()
    page = int(parts[2]) if len(parts) > 2 and parts[2].lstrip("-").isdigit() else 0
    sort = parts[3] if len(parts) > 3 and parts[3] in ("r", "t") else "r"
    await user_detail(c, int(parts[1]), page, sort)
    await c.answer()


@adm.callback_query(F.data == "x_uq")
async def x_uq(c: CallbackQuery, state: FSMContext):
    await state.set_state(AS.u_search)
    await show(c, "🔍 send the user's <b>id</b>, <b>@username</b> or part of the <b>name</b>:",
               kb([B("❌ cancel", "x_users:0:r", "danger")]))
    await c.answer()


@adm.message(AS.u_search, F.text)
async def got_u_search(m: Message, state: FSMContext):
    t = m.text.strip().lstrip("@")
    if not t:
        return
    if t.isdigit():
        rows = q("SELECT * FROM users WHERE id=?", (int(t),))
    else:
        like = f"%{t}%"
        rows = q("SELECT * FROM users WHERE username LIKE ? OR name LIKE ? LIMIT 10", (like, like))
    if not rows:
        return await show(m, "❌ no user found. send another id / @username / name:",
                          kb([B("❌ cancel", "x_users:0:r", "danger")]))
    await state.clear()
    if len(rows) == 1:
        return await user_detail(m, rows[0]["id"])
    btns = [[B(f"{(u['name'] or str(u['id']))[:24]} • {u['id']}", f"x_ud:{u['id']}:0:r", "primary")] for u in rows]
    btns.append([B("🔙 users", "x_users:0:r", "danger")])
    await show(m, f"🔍 {len(rows)} users found 👇", kb(*btns))


@adm.callback_query(F.data.startswith("x_dm:"))
async def x_dm(c: CallbackQuery, state: FSMContext):
    uid = int(c.data.split(":")[1])
    u = q("SELECT name FROM users WHERE id=?", (uid,), one=True)
    if not u:
        return await c.answer(sc("user not found"), show_alert=True)
    await state.set_state(AS.dm)
    await state.update_data(uid=uid)
    await show(c, f"📨 send the message for <b>{esc(u['name'] or uid)}</b> (<code>{uid}</code>).\n\n"
                  "it goes to the user from this bot (text, photo, video or file) with a support button.",
               kb([B("❌ cancel", f"x_ud:{uid}:0:r", "danger")]))
    await c.answer()


@adm.message(AS.dm)
async def got_dm(m: Message, state: FSMContext):
    uid = (await state.get_data()).get("uid")
    if not uid:
        return await state.clear()
    sr = support_btn_row("primary")
    try:
        await bot.copy_message(uid, m.chat.id, m.message_id, reply_markup=kb(sr) if sr else None)
    except Exception as e:
        return await show(m, f"❌ could not send (user may have blocked the bot).\n<code>{esc(str(e))[:150]}</code>",
                          kb([B("🔙 user", f"x_ud:{uid}:0:r", "danger")]))
    await state.clear()
    await show(m, "✅ message sent.", kb([B("👤 back to user", f"x_ud:{uid}:0:r", "success")]))


@adm.callback_query(F.data == "x_export")
async def x_export(c: CallbackQuery):
    spent = {r["user_id"]: (r["s"], r["n"]) for r in
             q("SELECT user_id, SUM(price) s, COUNT(*) n FROM purchases GROUP BY user_id")}
    lines = ["id,name,username,balance,referrals,joined,purchases,total_spent"]
    for u in q("SELECT * FROM users ORDER BY joined"):
        s, n = spent.get(u["id"], (0, 0))
        name = str(u["name"] or "").replace('"', '""')
        lines.append(f"{u['id']},\"{name}\",{u['username'] or ''},{u['balance']},{u['refs']},"
                     f"{time.strftime('%Y-%m-%d', time.localtime(u['joined'] or 0))},{n},{s}")
    await c.message.answer_document(BufferedInputFile("\n".join(lines).encode(), "users.csv"))
    await c.answer()


# ----- daily report -----
async def report_view(ev, off=0):
    off = max(0, int(off))
    t0, t1 = day_range(off)
    rows = q("SELECT pu.user_id, pu.price, pu.method, pu.ts, p.name pname, u.name uname FROM purchases pu "
             "LEFT JOIN products p ON p.id=pu.product_id LEFT JOIN users u ON u.id=pu.user_id "
             "WHERE pu.ts>=? AND pu.ts<? ORDER BY pu.ts", (t0, t1))
    total = sum(float(r["price"] or 0) for r in rows)
    buyers = len({r["user_id"] for r in rows})
    y0, y1 = day_range(off + 1)
    ysum = float(q("SELECT COALESCE(SUM(price),0) s FROM purchases WHERE ts>=? AND ts<?", (y0, y1), one=True)["s"])
    if ysum > 0:
        pct = (total - ysum) / ysum * 100
        cmp_line = f"{'▲' if pct >= 0 else '▼'} {pct:+.1f}% (prev day {inr(ysum)})"
    elif total > 0:
        cmp_line = f"▲ new (prev day {inr(0)})"
    else:
        cmp_line = f"— (prev day {inr(ysum)})"
    tops, topn = topups(None, t0, t1)
    bym = {}
    for r in rows:
        bym[r["method"] or "?"] = bym.get(r["method"] or "?", 0.0) + float(r["price"] or 0)
    meth = " • ".join(f"{esc(k)} {inr(v)}" for k, v in sorted(bym.items(), key=lambda kv: -kv[1]))
    label = ist(t0, "%a, %d %b %Y") + (" (today)" if off == 0 else " (yesterday)" if off == 1 else "")
    text = (f"📊 <b>daily report</b>\n📅 {label}\n━━━━━━━━━━━━━━━\n"
            f"💰 sales: <b>{inr(total)}</b>\n"
            f"🧾 orders: <b>{len(rows)}</b> • 👥 buyers: <b>{buyers}</b>\n"
            f"📈 vs prev day: {cmp_line}\n"
            + (f"💳 by method: {meth}\n" if meth else "")
            + f"👛 wallet top-ups: {inr(tops)} ({topn})\n")
    if rows:
        prods = {}
        for r in rows:
            k = r["pname"] or "deleted product"
            e = prods.setdefault(k, [0, 0.0])
            e[0] += 1
            e[1] += float(r["price"] or 0)
        text += "━━━━━━━━━━━━━━━\n🛍 <b>what was bought</b>\n"
        for k, (n, s) in sorted(prods.items(), key=lambda kv: -kv[1][1]):
            line = f"• {esc(k)} ×{n} — {inr(s)}\n"
            if len(text) + len(line) > 2000:
                text += "…\n"
                break
            text += line
        text += "━━━━━━━━━━━━━━━\n🧾 <b>orders</b>\n"
        shown = 0
        for r in reversed(rows):                 # newest first
            line = (f"{ist(r['ts'], '%I:%M %p')} • {esc((r['uname'] or '?')[:18])} "
                    f"(<code>{r['user_id']}</code>) • {esc(r['pname'] or '?')} • {inr(r['price'])}\n")
            if len(text) + len(line) > 3700:
                text += f"… +{len(rows) - shown} more\n"
                break
            text += line
            shown += 1
    else:
        text += "━━━━━━━━━━━━━━━\nno sales on this day."
    nav = [B("⬅️ prev day", f"x_rep:{off + 1}", "primary")]
    if off > 0:
        nav.append(B("next day ➡️", f"x_rep:{off - 1}", "primary"))
    rows_kb = [nav]
    if off > 0:
        rows_kb.append([B("📅 today", "x_rep:0", "success")])
    rows_kb.append([B("📈 sales graph", "x_graph:30", "success")])
    rows_kb.append([B("🔙 admin menu", "x_menu", "danger")])
    markup = kb(*rows_kb)
    if isinstance(ev, CallbackQuery) and ev.message and ev.message.photo:    # coming from the graph (photo)
        try:
            await ev.message.delete()
        except Exception:
            pass
        await ev.message.answer(sc(text), reply_markup=markup)
    else:
        await show(ev, text, markup)


@adm.callback_query(F.data.startswith("x_rep"))
async def x_rep(c: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = c.data.split(":")
    off = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    await report_view(c, off)
    await c.answer()


# ----- sales graph (stock-market style) -----
def sales_series(days):
    """[(date, amount, orders)] per IST day from the first sale (or last N days) up to today."""
    rows = q("SELECT strftime('%Y-%m-%d', ts + 19800, 'unixepoch') d, SUM(price) s, COUNT(*) n "
             "FROM purchases WHERE price>0 GROUP BY d ORDER BY d")
    if not rows:
        return []
    by = {r["d"]: (float(r["s"]), int(r["n"])) for r in rows}
    today = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)).date()
    first = datetime.date.fromisoformat(rows[0]["d"])
    start = max(first, today - datetime.timedelta(days=days - 1)) if days else first
    out, d0 = [], start
    while d0 <= today:
        s, n = by.get(d0.isoformat(), (0.0, 0))
        out.append((d0, s, n))
        d0 += datetime.timedelta(days=1)
    return out


def _nice_ceil(v):
    if v <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if v <= m * mag:
            return float(m * mag)
    return float(10 * mag)


def render_sales_chart(points, title, sub, total, pct, up) -> bytes:
    """Stock-style line chart of daily sales. points = [(date, amount, orders)]. Returns PNG bytes."""
    import io
    from PIL import Image, ImageDraw
    S = 2
    W, H = 1000 * S, 600 * S
    col = (34, 197, 94) if up else (239, 68, 68)
    grey = (150, 158, 178)
    img = Image.new("RGBA", (W, H), (13, 17, 28, 255))
    d = ImageDraw.Draw(img)
    f_title, _ = _font(24 * S)
    f_big, ttf = _font(60 * S)
    f_pill, _ = _font(30 * S)
    f_lbl, _ = _font(20 * S)
    rs = "₹" if ttf else "Rs "

    def tw(text, font):
        b = d.textbbox((0, 0), text, font=font)
        return b[2] - b[0]

    L, R, T, Bt = 150 * S, W - 50 * S, 250 * S, H - 90 * S
    d.text((L, 34 * S), title, font=f_title, fill=grey)
    d.text((L, 72 * S), f"{rs}{total:,.0f}", font=f_big, fill=(255, 255, 255))
    d.text((L, 160 * S), sub, font=f_lbl, fill=grey)
    arrow = ("▲ " if up else "▼ ") if ttf else ("+" if up else "-")
    ptxt = f"{arrow}{abs(pct):.1f}%"
    pw = tw(ptxt, f_pill)
    d.rounded_rectangle([R - pw - 50 * S, 80 * S, R, 146 * S], radius=33 * S, fill=col)
    d.text((R - pw - 25 * S, 93 * S), ptxt, font=f_pill, fill=(255, 255, 255))

    vals = [p[1] for p in points]
    top = _nice_ceil(max(vals) * 1.1) if max(vals) > 0 else 1.0
    for i in range(5):                                   # grid + y labels
        y = Bt - (Bt - T) * i / 4
        d.line([(L, y), (R, y)], fill=(38, 44, 62), width=S)
        v = top * i / 4
        lab = f"{v:,.0f}" if top >= 8 else f"{v:,.1f}"
        d.text((L - 16 * S - tw(lab, f_lbl), y - 12 * S), lab, font=f_lbl, fill=grey)

    n = len(points)

    def X(i):
        return (L + R) / 2 if n == 1 else L + (R - L) * i / (n - 1)

    def Y(v):
        return Bt - (Bt - T) * v / top

    pts = [(X(i), Y(v)) for i, v in enumerate(vals)]
    if n > 1:
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(ov).polygon([(pts[0][0], Bt)] + pts + [(pts[-1][0], Bt)], fill=col + (60,))
        img = Image.alpha_composite(img, ov)
        d = ImageDraw.Draw(img)
        d.line(pts, fill=col, width=5 * S, joint="curve")
    if n <= 31:
        for x, y in pts[:-1]:
            d.ellipse([x - 5 * S, y - 5 * S, x + 5 * S, y + 5 * S], fill=col)
    lx, ly = pts[-1]
    d.ellipse([lx - 11 * S, ly - 11 * S, lx + 11 * S, ly + 11 * S], fill=(255, 255, 255))
    d.ellipse([lx - 7 * S, ly - 7 * S, lx + 7 * S, ly + 7 * S], fill=col)
    lab = f"{rs}{vals[-1]:,.0f}"
    lw = tw(lab, f_lbl)
    d.text((min(max(lx - lw / 2, L), R - lw), max(ly - 46 * S, T - 30 * S)), lab, font=f_lbl, fill=(255, 255, 255))

    idxs = sorted({round(i * (n - 1) / 5) for i in range(6)}) if n > 1 else [0]
    for i in idxs:                                       # x labels (dates)
        lab = points[i][0].strftime("%d %b")
        w = tw(lab, f_lbl)
        x = min(max(X(i) - w / 2, L - 10 * S), W - 20 * S - w)
        d.text((x, Bt + 18 * S), lab, font=f_lbl, fill=grey)

    out = img.convert("RGB").resize((W // S, H // S), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


@adm.callback_query(F.data.startswith("x_graph"))
async def x_graph(c: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = c.data.split(":")
    days = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 30
    if days not in (7, 30, 0):
        days = 30
    pts = sales_series(days)
    if not pts:
        return await c.answer(sc("no sales yet"), show_alert=True)
    await c.answer()
    vals = [p[1] for p in pts]
    n = len(vals)
    total, orders = sum(vals), sum(p[2] for p in pts)
    if n >= 2:
        h = n // 2
        a, b = sum(vals[:h]), sum(vals[n - h:])           # first half vs last half (same length)
        pct = (b - a) / a * 100 if a > 0 else (100.0 if b > 0 else 0.0)
        up = b >= a
    else:
        pct, up = 0.0, True
    best = max(pts, key=lambda p: p[1])
    period = "last 7 days" if days == 7 else "last 30 days" if days == 30 else "all time"
    title = "SALES  •  " + period.upper()
    sub = f"{orders} orders  •  avg {total / n:,.0f}/day  •  best {best[1]:,.0f} on {best[0].strftime('%d %b')}"
    cap = (f"📈 <b>sales graph</b> — {period}\n"
           f"💰 total: <b>{inr(total)}</b> • 🧾 {orders} orders\n"
           f"{'▲' if up else '▼'} trend: <b>{pct:+.1f}%</b> (2nd half vs 1st half of the period)\n"
           f"🔝 best day: {inr(best[1])} on {best[0].strftime('%d %b %Y')}\n"
           f"📅 average: {inr(total / n)} / day")

    def gb(label, dd):
        return B(("• " if days == dd else "") + label, f"x_graph:{dd}", "success" if days == dd else "primary")
    markup = kb([gb("7 days", 7), gb("30 days", 30), gb("all time", 0)],
                [B("📊 daily report", "x_rep:0", "primary"), B("🔙 admin menu", "x_gback", "danger")])
    chat_id = c.message.chat.id
    try:
        png = await asyncio.to_thread(render_sales_chart, pts, title, sub, total, pct, up)
    except Exception as e:
        log.warning("chart render fail: %s", e)
        return await c.message.answer(sc(cap + "\n\n(graph image could not be drawn)"), reply_markup=markup)
    try:
        await c.message.delete()
    except Exception:
        pass
    await bot.send_photo(chat_id, BufferedInputFile(png, "sales.png"), caption=sc(cap), reply_markup=markup)


@adm.callback_query(F.data == "x_gback")
async def x_gback(c: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await c.message.delete()
    except Exception:
        pass
    await bot.send_message(c.message.chat.id, sc("🛠 <b>admin panel</b>"), reply_markup=admin_kb(c.from_user.id))
    await c.answer()


# ----- coupons -----
_cbc_running = set()                              # coupon broadcast double-click guard


def coupon_summary(c) -> str:
    lim = f"first {c['max_uses']} users" if c["max_uses"] else "everyone (unlimited)"
    exp = ist(c["expires_at"], "%d %b %Y, %I:%M %p") if c["expires_at"] else "no expiry"
    return (f"🎟 <b>{esc(c['code'])}</b>\n"
            f"💸 discount: <b>{coupon_text(c)}</b>\n"
            f"👥 claims: <b>{c['used']}</b> / {c['max_uses'] or '∞'}  ({lim})\n"
            f"⏳ valid till: {exp}")


def coupon_status(c) -> str:
    if not c["active"]:
        return "⛔ inactive"
    if coupon_expired(c):
        return "⌛ expired"
    if c["max_uses"] and c["used"] >= c["max_uses"]:
        return "😔 limit full"
    return "✅ live"


async def coupons_view(ev):
    rows = q("SELECT * FROM coupons ORDER BY id DESC LIMIT 60")
    btns = [[B(f"🎟 {r['code']} • {coupon_text(r)} • {r['used']}/{r['max_uses'] or '∞'} • {coupon_status(r)}",
               f"x_cv:{r['id']}", "primary")] for r in rows]
    btns.append([B("➕ create coupon", "x_cnew", "success")])
    btns.append([B("🔙 admin menu", "x_menu", "danger")])
    await show(ev, "🎟 <b>coupons</b>\n\ntap a coupon to broadcast / manage it.", kb(*btns))


async def coupon_detail(ev, cid, note=""):
    c = q("SELECT * FROM coupons WHERE id=?", (cid,), one=True)
    if not c:
        return await show(ev, "❌ coupon not found.", kb([B("🔙 coupons", "x_coupons", "danger")]))
    text = f"{note}{coupon_summary(c)}\n📌 status: {coupon_status(c)}\n\nchoose where to send this coupon 👇"
    await show(ev, text, kb(
        [B("📢 broadcast to all users", f"x_cbc:{cid}", "success")],
        [B("👤 specific user", f"x_cus:{cid}", "primary")],
        [B("🧾 post to proof channel", f"x_cpr:{cid}", "primary")],
        [B("🗑 delete coupon", f"x_cdel:{cid}", "danger")],
        [B("🔙 coupons", "x_coupons", "danger")]))


@adm.callback_query(F.data == "x_coupons")
async def x_coupons(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await coupons_view(c)
    await c.answer()


@adm.callback_query(F.data.startswith("x_cv:"))
async def x_cv(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await coupon_detail(c, int(c.data.split(":")[1]))
    await c.answer()


@adm.callback_query(F.data.startswith("x_cdel:"))
async def x_cdel(c: CallbackQuery):
    cid = int(c.data.split(":")[1])
    ex("DELETE FROM coupons WHERE id=?", (cid,))
    ex("DELETE FROM coupon_claims WHERE coupon_id=?", (cid,))
    await coupons_view(c)
    await c.answer(sc("deleted"))


CP_CANCEL = lambda: kb([B("❌ cancel", "x_cancel", "danger")])  # noqa: E731


@adm.callback_query(F.data == "x_cnew")
async def x_cnew(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AS.c_code)
    await show(c, "🎟 <b>new coupon</b>\n\nstep 1/4: send coupon <b>code</b> (e.g. OFFER5)\n"
                  "only A-Z, 0-9, - and _ (3-20 characters):", CP_CANCEL())
    await c.answer()


@adm.message(AS.c_code)
async def c_code(m: Message, state: FSMContext):
    code = (m.text or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{3,20}", code):
        return await show(m, "❌ invalid code. use A-Z, 0-9, - or _ (3-20 characters). send again:", CP_CANCEL())
    if q("SELECT 1 FROM coupons WHERE code=?", (code,), one=True):
        return await show(m, "❌ this code already exists. send another code:", CP_CANCEL())
    await state.update_data(code=code)
    await show(m, f"✅ code: <code>{code}</code>\n\nstep 2/4: choose discount type 👇",
               kb([B("₹ flat amount", "x_ctype:flat", "success"), B("% percent", "x_ctype:pct", "primary")],
                  [B("❌ cancel", "x_cancel", "danger")]))


@adm.callback_query(F.data.startswith("x_ctype:"))
async def x_ctype(c: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    if not d.get("code"):
        return await c.answer(sc("session expired, start again"), show_alert=True)
    t = c.data.split(":")[1]
    await state.update_data(ctype=t)
    await state.set_state(AS.c_pct)
    await show(c, "step 2/4: send the discount <b>amount in ₹</b> (e.g. 50):" if t == "flat"
               else "step 2/4: send discount <b>percent</b> (1-100):", CP_CANCEL())
    await c.answer()


@adm.message(AS.c_pct)
async def c_pct(m: Message, state: FSMContext):
    d = await state.get_data()
    try:
        v = float((m.text or "").replace("₹", "").replace("%", "").strip())
        if d.get("ctype") == "flat":
            assert 0 < v <= 100000
            v = round(v, 2)
        else:
            assert 1 <= v <= 100
            v = int(v)
    except Exception:
        return await show(m, "❌ send a valid number" + (" (₹1 - 100000):" if d.get("ctype") == "flat"
                                                          else " between 1 and 100:"), CP_CANCEL())
    await state.update_data(val=v)
    await state.set_state(AS.c_max)
    await show(m, "step 3/4: how many users can claim it? send a number (first N users)\n"
                  "or tap <b>skip</b> for unlimited:",
               kb([B("⏭ skip (unlimited)", "x_cskip", "primary")], [B("❌ cancel", "x_cancel", "danger")]))


async def ask_duration(ev, state):
    await state.set_state(AS.c_dur)
    await show(ev, "step 4/4: how long is the coupon <b>valid</b>? 👇",
               kb([B("1 hour", "x_cdur:3600", "primary"), B("6 hours", "x_cdur:21600", "primary")],
                  [B("24 hours", "x_cdur:86400", "primary"), B("7 days", "x_cdur:604800", "primary")],
                  [B("✏️ custom (hours)", "x_cdur:c", "success")],
                  [B("❌ cancel", "x_cancel", "danger")]))


@adm.message(AS.c_max)
async def c_max(m: Message, state: FSMContext):
    try:
        mx = int((m.text or "").strip())
        assert 0 <= mx <= 10_000_000
    except Exception:
        return await show(m, "❌ send a number (0 = unlimited) or tap skip:",
                          kb([B("⏭ skip (unlimited)", "x_cskip", "primary")], [B("❌ cancel", "x_cancel", "danger")]))
    await state.update_data(mx=mx)
    await ask_duration(m, state)


@adm.callback_query(F.data == "x_cskip")
async def x_cskip(c: CallbackQuery, state: FSMContext):
    if await state.get_state() != AS.c_max.state:
        return await c.answer()
    await state.update_data(mx=0)
    await ask_duration(c, state)
    await c.answer()


async def finish_coupon(ev, state, secs):
    d = await state.get_data()
    if not d.get("code") or d.get("val") is None:
        await state.clear()
        return await show(ev, "❌ session expired. start again.", BACK())
    flat = d["val"] if d.get("ctype") == "flat" else 0
    pct = 0 if d.get("ctype") == "flat" else int(d["val"])
    now = int(time.time())
    try:
        cur = ex("INSERT INTO coupons(code,percent,flat,max_uses,used,active,expires_at,created_at) "
                 "VALUES(?,?,?,?,0,1,?,?)", (d["code"], pct, flat, int(d.get("mx") or 0), now + int(secs), now))
    except sqlite3.IntegrityError:
        await state.clear()
        return await show(ev, "❌ this code already exists. start again.", BACK())
    await state.clear()
    await coupon_detail(ev, cur.lastrowid, "✅ <b>coupon created!</b>\n\n")


@adm.callback_query(F.data.startswith("x_cdur:"))
async def x_cdur(c: CallbackQuery, state: FSMContext):
    if await state.get_state() != AS.c_dur.state:
        return await c.answer()
    v = c.data.split(":")[1]
    if v == "c":
        await show(c, "✏️ send validity in <b>hours</b> (e.g. 12 or 0.5):",
                   kb([B("❌ cancel", "x_cancel", "danger")]))
        return await c.answer()
    await finish_coupon(c, state, int(v))
    await c.answer()


@adm.message(AS.c_dur)
async def got_c_dur(m: Message, state: FSMContext):
    try:
        h = float((m.text or "").strip())
        assert 0.05 <= h <= 24 * 365
    except Exception:
        return await show(m, "❌ send hours as a number (e.g. 12):", kb([B("❌ cancel", "x_cancel", "danger")]))
    await finish_coupon(m, state, int(h * 3600))


# ----- coupon sending -----
async def coupon_message(cid, channel=False):
    c = q("SELECT * FROM coupons WHERE id=?", (cid,), one=True)
    exp = ist(c["expires_at"], "%d %b %Y, %I:%M %p") if c["expires_at"] else "no expiry"
    lim = f"first <b>{c['max_uses']}</b> users only" if c["max_uses"] else "for everyone"
    text = (f"🎉 <b>special coupon!</b>\n\n"
            f"🎟 code: <code>{esc(c['code'])}</code>\n"
            f"💸 discount: <b>{coupon_text(c)}</b>\n"
            f"👥 {lim}\n"
            f"⏳ valid till: {exp}\n\n"
            "tap <b>claim</b> before it ends 👇")
    markup = None
    if channel:
        try:
            uname = (await bot.get_me()).username
        except Exception:
            uname = ""
        if uname:
            markup = kb([B("🎟 claim", url=f"https://t.me/{uname}?start=cp_{cid}", style="success")])
    else:
        markup = kb([B("🎟 claim", f"cpc:{cid}", "success")])
    return sc(text), markup


async def send_retry(uid, text, markup=None) -> str:
    """ok / blocked / failed  (flood limit par ruk kar dobara try)."""
    for _ in range(3):
        try:
            await bot.send_message(uid, text, reply_markup=markup)
            return "ok"
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except TelegramForbiddenError:
            return "blocked"
        except TelegramBadRequest:
            return "failed"
        except Exception as e:
            log.warning("send_retry %s: %s", uid, e)
            return "failed"
    return "failed"


async def run_coupon_bc(cid, admin_id):
    ok = blocked = failed = 0
    try:
        text, markup = await coupon_message(cid)
        for u in q("SELECT id FROM users"):
            r = await send_retry(u["id"], text, markup)
            if r == "ok":
                ok += 1
            elif r == "blocked":
                blocked += 1
            else:
                failed += 1
            await asyncio.sleep(0.05)
    except Exception as e:
        log.warning("coupon broadcast error: %s", e)
    finally:
        _cbc_running.discard(cid)
    await say(admin_id, f"📢 coupon broadcast done.\n✅ sent: {ok}\n🚫 blocked bot: {blocked}\n⚠️ failed: {failed}",
              kb([B("🔙 coupon", f"x_cv:{cid}", "primary")]))


@adm.callback_query(F.data.startswith("x_cbc:"))
async def x_cbc(c: CallbackQuery):
    if not has(c.from_user.id, "broadcast"):
        return await c.answer(sc("⛔ you don't have broadcast permission"), show_alert=True)
    cid = int(c.data.split(":")[1])
    cp = q("SELECT * FROM coupons WHERE id=?", (cid,), one=True)
    if not cp:
        return await c.answer(sc("coupon not found"), show_alert=True)
    if coupon_status(cp) != "✅ live":
        return await c.answer(sc(f"coupon is not live ({coupon_status(cp)})"), show_alert=True)
    n = q("SELECT COUNT(*) n FROM users", one=True)["n"]
    await show(c, f"📢 <b>confirm broadcast</b>\n\n{coupon_summary(cp)}\n\nwill be sent to <b>{n}</b> users.",
               kb([B("✅ confirm & send", f"x_cbcok:{cid}", "success")],
                  [B("❌ cancel", f"x_cv:{cid}", "danger")]))
    await c.answer()


@adm.callback_query(F.data.startswith("x_cbcok:"))
async def x_cbcok(c: CallbackQuery):
    if not has(c.from_user.id, "broadcast"):
        return await c.answer(sc("⛔ you don't have broadcast permission"), show_alert=True)
    cid = int(c.data.split(":")[1])
    if cid in _cbc_running:
        return await c.answer(sc("already sending"), show_alert=True)
    if not q("SELECT 1 FROM coupons WHERE id=?", (cid,), one=True):
        return await c.answer(sc("coupon not found"), show_alert=True)
    _cbc_running.add(cid)
    bg(run_coupon_bc(cid, c.from_user.id))
    await coupon_detail(c, cid, "📢 broadcast started in background. you will get a summary when it finishes.\n\n")
    await c.answer()


@adm.callback_query(F.data.startswith("x_cus:"))
async def x_cus(c: CallbackQuery, state: FSMContext):
    cid = int(c.data.split(":")[1])
    await state.set_state(AS.c_spec)
    await state.update_data(cid=cid)
    await show(c, "👤 send the <b>user id</b> who should get this coupon:",
               kb([B("🔙 back", f"x_cv:{cid}", "danger")]))
    await c.answer()


@adm.message(AS.c_spec)
async def got_c_spec(m: Message, state: FSMContext):
    cid = (await state.get_data()).get("cid")
    back = kb([B("🔙 coupon", f"x_cv:{cid}", "danger")])
    t = (m.text or "").strip()
    if not cid or not q("SELECT 1 FROM coupons WHERE id=?", (cid,), one=True):
        await state.clear()
        return await show(m, "❌ coupon not found.", BACK())
    if not t.isdigit() or not q("SELECT 1 FROM users WHERE id=?", (int(t),), one=True):
        return await show(m, "❌ invalid id or user not in database. send the user id again:", back)
    text, markup = await coupon_message(cid)
    r = await send_retry(int(t), text, markup)
    await state.clear()
    await show(m, {"ok": f"✅ coupon sent to <code>{t}</code>.",
                   "blocked": "⚠️ user has blocked the bot - not delivered."}.get(r, "⚠️ could not send."),
               kb([B("🔙 coupon", f"x_cv:{cid}", "primary")]))


@adm.callback_query(F.data.startswith("x_cpr:"))
async def x_cpr(c: CallbackQuery):
    cid = int(c.data.split(":")[1])
    targets = proof_targets()
    if not targets:
        return await c.answer(sc("proof channel not set - add it in settings first"), show_alert=True)
    if not q("SELECT 1 FROM coupons WHERE id=?", (cid,), one=True):
        return await c.answer(sc("coupon not found"), show_alert=True)
    text, markup = await coupon_message(cid, channel=True)
    ok = fail = 0
    for t in targets:
        try:
            await bot.send_message(t, text, reply_markup=markup)
            ok += 1
        except Exception as e:
            fail += 1
            log.warning("coupon proof post fail %s: %s", t, e)
    await coupon_detail(c, cid, f"🧾 posted to proof channel: ✅ {ok}  ⚠️ {fail}\n\n")
    await c.answer()


# ====================== ADMIN: KICK USER ======================
def _kparse(c: CallbackQuery):
    try:
        _, uid, pid = c.data.split(":")
        return int(uid), int(pid)
    except Exception:
        return None


async def dm_user(uid, text, markup=None) -> bool:
    """user ko seedha message (text pehle se sc() ho chuka ho). False = user ne bot block kiya / fail."""
    try:
        await bot.send_message(uid, text, reply_markup=markup)
        return True
    except Exception as e:
        log.info("dm_user %s: %s", uid, e)
        return False


async def revoke_user_links(uid, pid):
    """Is user ke is product ke saare unused invite / direct links revoke."""
    for tbl in ("invites", "direct_links"):
        for r in q(f"SELECT link, chat_id FROM {tbl} WHERE user_id=? AND product_id=? AND used=0", (uid, pid)):
            try:
                await bot.revoke_chat_invite_link(r["chat_id"], r["link"])
            except Exception:
                pass
            ex(f"UPDATE {tbl} SET used=2 WHERE link=?", (r["link"],))


async def kick_user_view(ev, uid):
    back = kb([B("🔙 admin menu", "x_menu", "danger")])
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        return await show(ev, "❌ user not found in database.", back)
    rows = q("SELECT id, name FROM products WHERE id IN (SELECT product_id FROM purchases WHERE user_id=?) "
             "ORDER BY name LIMIT 50", (uid,))
    kicked = {r["product_id"] for r in q("SELECT product_id FROM kicked_access WHERE user_id=?", (uid,))}
    un = f"<code>@{esc(u['username'])}</code>" if u["username"] else "—"
    text = (f"🚫 <b>kick user</b>\n\n👤 <b>{esc(u['name'] or '?')}</b>\n🆔 <code>{uid}</code>\n🔗 username: {un}\n"
            f"👛 wallet: {inr(u['balance'])}\n━━━━━━━━━━━━━━━\n")
    text += ("🛒 purchased products — tap one 👇\n🚫 = access removed" if rows else "no purchases yet.")
    btns = [[B(("🚫 " if r["id"] in kicked else "") + r["name"], f"x_kp:{uid}:{r['id']}",
               "danger" if r["id"] in kicked else "primary")] for r in rows]
    btns.append([B("🔙 admin menu", "x_menu", "danger")])
    await show(ev, text, kb(*btns))


async def kick_prod_view(ev, uid, pid, note=""):
    p = prod(pid)
    k = q("SELECT * FROM kicked_access WHERE user_id=? AND product_id=?", (uid, pid), one=True)
    if not p:
        return await show(ev, "❌ product not found.", kb([B("🔙 back", f"x_kv:{uid}", "danger")]))
    st = f"🚫 kicked ({ist(k['kicked_at'], '%d %b %y')})" if k else "✅ active"
    text = (f"{note}📦 <b>{esc(p['name'])}</b>\n🆔 user: <code>{uid}</code>\n📌 status: {st}\n"
            + (f"📝 reason: {esc(k['reason'])}\n" if k and k["reason"] else "")
            + "\nchoose an action 👇")
    await show(ev, text, kb(
        [B("🔁 resend link", f"x_kr:{uid}:{pid}", "success")],
        [B("🚫 kick out", f"x_ko:{uid}:{pid}", "danger")],
        [B("💬 reply to user", f"x_kd:{uid}:{pid}", "primary")],
        [B("🔙 back", f"x_kv:{uid}", "danger")]))


@adm.callback_query(F.data == "x_kick")
async def x_kick(c: CallbackQuery, state: FSMContext):
    await state.set_state(AS.kick_uid)
    await show(c, "🚫 <b>kick user</b>\n\nsend the <b>user id</b>:", kb([B("❌ cancel", "x_cancel", "danger")]))
    await c.answer()


@adm.message(AS.kick_uid)
async def got_kick_uid(m: Message, state: FSMContext):
    t = (m.text or "").strip()
    if not t.isdigit():
        return await show(m, "❌ send a numeric user id:", kb([B("❌ cancel", "x_cancel", "danger")]))
    if not q("SELECT 1 FROM users WHERE id=?", (int(t),), one=True):
        return await show(m, "❌ user not found in database. send another id:",
                          kb([B("❌ cancel", "x_cancel", "danger")]))
    await state.clear()
    await kick_user_view(m, int(t))


@adm.callback_query(F.data.startswith("x_kv:"))
async def x_kv(c: CallbackQuery, state: FSMContext):
    await state.clear()
    uid = c.data.split(":")[1]
    if not uid.isdigit():
        return await c.answer()
    await kick_user_view(c, int(uid))
    await c.answer()


@adm.callback_query(F.data.startswith("x_kp:"))
async def x_kp(c: CallbackQuery, state: FSMContext):
    await state.clear()
    r = _kparse(c)
    if not r:
        return await c.answer()
    await kick_prod_view(c, *r)
    await c.answer()


@adm.callback_query(F.data.startswith("x_ko:"))
async def x_ko(c: CallbackQuery):
    r = _kparse(c)
    p = prod(r[1]) if r else None
    if not p:
        return await c.answer(sc("product not found"), show_alert=True)
    uid, pid = r
    await show(c, f"⚠️ <b>confirm kick</b>\n\nremove <code>{uid}</code> from <b>{esc(p['name'])}</b>?\n\n"
                  "• removed from the private channel\n• old links revoked\n"
                  "• removed from purchased list, cannot get a link again until you press resend",
               kb([B("✅ yes, kick out", f"x_kok:{uid}:{pid}", "danger")],
                  [B("❌ cancel", f"x_kp:{uid}:{pid}", "success")]))
    await c.answer()


@adm.callback_query(F.data.startswith("x_kok:"))
async def x_kok(c: CallbackQuery):
    r = _kparse(c)
    p = prod(r[1]) if r else None
    if not p:
        return await c.answer(sc("product not found"), show_alert=True)
    uid, pid = r
    notes = []
    gid = p["group_id"]
    if gid:
        try:
            await bot.ban_chat_member(gid, uid)
        except (TelegramBadRequest, TelegramForbiddenError) as e:
            es = str(e).lower()
            if "participant" in es or "user not found" in es:
                notes.append("user was not in the channel")
            else:
                return await show(c, "❌ <b>kick failed</b> — bot could not remove the user.\n"
                                     "make the bot admin in that channel with <b>ban users</b> permission.\n\n"
                                     f"<code>{esc(str(e))[:200]}</code>",
                                  kb([B("🔙 back", f"x_kp:{uid}:{pid}", "danger")]))
        except Exception as e:
            return await show(c, f"❌ kick failed: <code>{esc(str(e))[:200]}</code>",
                              kb([B("🔙 back", f"x_kp:{uid}:{pid}", "danger")]))
        try:
            await bot.unban_chat_member(gid, uid, only_if_banned=True)     # taaki resend par wapas aa sake
        except Exception as e:
            notes.append("unban failed (user may stay banned until resend)")
            log.warning("unban fail: %s", e)
    else:
        notes.append("this product has no private channel - only access removed in database")
    await revoke_user_links(uid, pid)
    ex("INSERT OR REPLACE INTO kicked_access(user_id,product_id,kicked_at,reason,admin_id) VALUES(?,?,?,?,?)",
       (uid, pid, int(time.time()), "", c.from_user.id))
    sr = support_btn_row("primary")
    sent = await dm_user(uid, sc(f"🚫 <b>access removed</b>\n\nyour access to <b>{esc(p['name'])}</b> has been "
                                 "removed by admin.\nif you think this is a mistake, contact support."),
                         kb(sr) if sr else None)
    if not sent:
        notes.append("user has blocked the bot - could not notify")
    await kick_prod_view(c, uid, pid, "✅ <b>user kicked out.</b>"
                         + ("\n⚠️ " + " • ".join(notes) if notes else "") + "\n\n")
    await c.answer()


@adm.callback_query(F.data.startswith("x_kr:"))
async def x_kr(c: CallbackQuery):
    r = _kparse(c)
    p = prod(r[1]) if r else None
    if not p:
        return await c.answer(sc("product not found"), show_alert=True)
    uid, pid = r
    ex("DELETE FROM kicked_access WHERE user_id=? AND product_id=?", (uid, pid))
    await revoke_user_links(uid, pid)
    note = ""
    if p["group_id"]:
        try:
            await bot.unban_chat_member(p["group_id"], uid, only_if_banned=True)
        except Exception as e:
            note = "\n⚠️ could not unban (check bot admin rights)"
            log.warning("resend unban fail: %s", e)
    sent = await dm_user(uid, sc(f"✅ <b>access restored</b>\n\nyour access to <b>{esc(p['name'])}</b> "
                                 "is active again. your link is below 👇"))
    if sent:
        if p["group_id"]:
            await send_direct_access(uid, p)
        else:
            await deliver(uid, pid)
    else:
        note += "\n⚠️ user has blocked the bot - link could not be sent (access is restored in database)"
    await kick_prod_view(c, uid, pid, "✅ <b>link resent, access restored.</b>" + note + "\n\n")
    await c.answer()


@adm.callback_query(F.data.startswith("x_kd:"))
async def x_kd(c: CallbackQuery, state: FSMContext):
    r = _kparse(c)
    p = prod(r[1]) if r else None
    if not p:
        return await c.answer(sc("product not found"), show_alert=True)
    uid, pid = r
    await state.set_state(AS.kick_reply)
    await state.update_data(uid=uid, pid=pid)
    await show(c, f"💬 send the message for user <code>{uid}</code> about <b>{esc(p['name'])}</b> "
                  "(e.g. why access was removed):", kb([B("❌ cancel", f"x_kp:{uid}:{pid}", "danger")]))
    await c.answer()


@adm.message(AS.kick_reply)
async def got_kick_reply(m: Message, state: FSMContext):
    d = await state.get_data()
    uid, pid = d.get("uid"), d.get("pid")
    p = prod(pid) if pid else None
    if not uid or not p:
        await state.clear()
        return await show(m, "❌ session expired.", BACK())
    if not m.text:
        return await show(m, "❌ send the reply as text:",
                          kb([B("❌ cancel", f"x_kp:{uid}:{pid}", "danger")]))
    sr = support_btn_row("primary")
    sent = await dm_user(uid, sc(f"💬 <b>{esc(p['name'])}</b>") + "\n\n" + esc(m.text), kb(sr) if sr else None)
    if is_kicked(uid, pid):
        ex("UPDATE kicked_access SET reason=? WHERE user_id=? AND product_id=?", (m.text[:500], uid, pid))
    await state.clear()
    await kick_prod_view(m, uid, pid, ("✅ <b>reply sent to user.</b>" if sent else
                                       "⚠️ user has blocked the bot - reply not delivered.") + "\n\n")


# ====================== ADMIN: ADD FUND TO USER WALLET (owner only) ======================
@adm.callback_query(F.data == "x_wf")
async def x_wf(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(c, "💰 <b>add fund / channel</b>\n\nkya karna hai?",
               kb([B("💵 add fund", "x_wfa", "success")],
                  [B("🔗 send private channel", "x_scl", "primary")],
                  [B("🔙 admin menu", "x_menu", "danger")]))
    await c.answer()


@adm.callback_query(F.data == "x_wfa")
async def x_wfa(c: CallbackQuery, state: FSMContext):
    await state.set_state(AS.wf_uid)
    await show(c, "💰 <b>add fund to user wallet</b>\n\nsend the <b>user id</b>:", CP_CANCEL())
    await c.answer()


@adm.message(AS.wf_uid)
async def got_wf_uid(m: Message, state: FSMContext):
    t = (m.text or "").strip()
    u = q("SELECT * FROM users WHERE id=?", (int(t),), one=True) if t.isdigit() else None
    if not u:
        return await show(m, "❌ invalid id or user not in database. send the user id again:", CP_CANCEL())
    await state.update_data(uid=u["id"])
    await state.set_state(AS.wf_amt)
    await show(m, f"👤 <b>{esc(u['name'] or '?')}</b> (<code>{u['id']}</code>)\n👛 balance: {inr(u['balance'])}\n\n"
                  "send the <b>amount in ₹</b> to add:", CP_CANCEL())


@adm.message(AS.wf_amt)
async def got_wf_amt(m: Message, state: FSMContext):
    try:
        amt = round(float((m.text or "").replace("₹", "").strip()), 2)
        assert 0 < amt <= 100000
    except Exception:
        return await show(m, "❌ send a valid amount (1 - 100000):", CP_CANCEL())
    uid = (await state.get_data()).get("uid")
    await state.update_data(amt=amt)
    await show(m, f"✅ <b>confirm</b>\n\nadd <b>{inr(amt)}</b> to user <code>{uid}</code>'s wallet?",
               kb([B("✅ confirm", "x_wfok", "success")], [B("❌ cancel", "x_cancel", "danger")]))


@adm.callback_query(F.data == "x_wfok")
async def x_wfok(c: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    uid, amt = d.get("uid"), d.get("amt")
    if not uid or not amt:
        await state.clear()
        return await c.answer(sc("session expired"), show_alert=True)
    await state.clear()                                         # double click se do baar credit na ho
    if not ex("UPDATE users SET balance=balance+? WHERE id=?", (amt, uid)).rowcount:
        return await show(c, "❌ user not found.", BACK())
    ex("INSERT INTO wallet_credits(user_id,admin_id,amount,ts) VALUES(?,?,?,?)",
       (uid, c.from_user.id, amt, int(time.time())))
    bal = balance_of(uid)
    mine = owned_ids(uid)
    btns = [[B(f"{p['name']} • {inr(p['price'])}", f"prod:{p['id']}", "success" if p["id"] in mine else "primary")]
            for p in q("SELECT * FROM products WHERE active=1 ORDER BY sort, id")[:40]]
    btns.append([B("👛 my wallet", "wallet", "primary")])
    sent = await say(uid, f"💰 aapke wallet me <b>{inr(amt)}</b> add kar diya gaya hai.\n"
                          f"👛 current balance: <b>{inr(bal)}</b>\n\nneeche se product chuno aur seedha kharido 👇",
                     kb(*btns), keep=True)
    await show(c, f"✅ <b>{inr(amt)}</b> added to <code>{uid}</code>. new balance: {inr(bal)}"
               + ("" if sent else "\n⚠️ user has blocked the bot - credit done but message not delivered."),
               kb([B("🔗 send private channel", f"x_scl:{uid}", "primary")],
                  [B("🔙 admin menu", "x_menu", "danger")]))
    await c.answer()


# ----- send private channel link to a user -----
async def sc_list(ev, uid):
    rows, have = [], owned_ids(uid)
    for p in q("SELECT * FROM products ORDER BY sort, id")[:95]:
        mark = "" if p["group_id"] else "⚠️ "
        rows.append([B(f"{mark}{p['name']} - {inr(p['price'])}", f"x_scp:{uid}:{p['id']}",
                       "success" if p["id"] in have else "primary")])
    rows.append([B("🔙 back", "x_wf", "danger")])
    await show(ev, f"📦 <b>product chuno</b>\n\nuser: <code>{uid}</code>\n🟢 = user ne kharida hai\n🔵 = nahi kharida\n⚠️ = channel set nahi hai", kb(*rows))


@adm.callback_query(F.data.startswith("x_scl"))
async def x_scl(c: CallbackQuery, state: FSMContext):
    await state.clear()
    _, _, uid = c.data.partition(":")
    if uid:
        await sc_list(c, int(uid))
    else:
        await state.set_state(AS.sc_uid)
        await show(c, "🔗 <b>send private channel</b>\n\nsend the <b>user id</b>:", CP_CANCEL())
    await c.answer()


@adm.message(AS.sc_uid)
async def got_sc_uid(m: Message, state: FSMContext):
    t = (m.text or "").strip()
    if not (t.isdigit() and q("SELECT 1 FROM users WHERE id=?", (int(t),), one=True)):
        return await show(m, "❌ invalid id or user not in database. send the user id again:", CP_CANCEL())
    await state.clear()
    await sc_list(m, int(t))


@adm.callback_query(F.data.startswith("x_scp:"))
async def x_scp(c: CallbackQuery):
    uid, pid = map(int, c.data.split(":")[1:])
    p = prod(pid)
    if not p or not p["group_id"]:
        return await c.answer("is product me private channel set nahi hai", show_alert=True)
    if is_kicked(uid, pid):
        return await c.answer("ye user is product se kick hai. pehle kick user menu se restore karo.", show_alert=True)
    await show(c, f"✅ <b>confirm</b>\n\n📦 {esc(p['name'])}\n👤 <code>{uid}</code>\n\nchannel link bhejna hai?",
               kb([B("📤 confirm and send", f"x_scs:{uid}:{pid}", "success")],
                  [B("🔙 back", f"x_scl:{uid}", "danger")]))
    await c.answer()


@adm.callback_query(F.data.startswith("x_scs:"))
async def x_scs(c: CallbackQuery):
    uid, pid = map(int, c.data.split(":")[1:])
    p = prod(pid)
    if not p or not p["group_id"] or is_kicked(uid, pid):
        return await c.answer("link nahi bhej sakte", show_alert=True)
    await c.answer()
    gid = p["group_id"]
    for r in q("SELECT link, chat_id FROM invites WHERE user_id=? AND product_id=? AND used=0", (uid, pid)):
        try:
            await bot.revoke_chat_invite_link(r["chat_id"], r["link"])     # purana link band
        except Exception:
            pass
        ex("UPDATE invites SET used=2 WHERE link=?", (r["link"],))
    after = kb([B("🔙 back", "x_wf", "danger"), B("🔗 another channel link", f"x_scl:{uid}", "primary")])
    try:
        # join-request link: sirf isi user id ko approve karega (on_join_request), phir turant band
        link = (await bot.create_chat_invite_link(
            gid, name=f"admin {uid}"[:32], creates_join_request=True,
            expire_date=int(time.time()) + INVITE_TTL)).invite_link
    except Exception as e:
        return await show(c, f"❌ link nahi bana. bot channel me admin hai? {esc(e)}", after)
    ex("INSERT OR REPLACE INTO invites(link,user_id,product_id,chat_id,used,ts) VALUES(?,?,?,?,0,?)",
       (link, uid, pid, gid, int(time.time())))
    desc = f"\n\n<blockquote>{esc(p['description'])}</blockquote>" if p["description"] else ""
    sent = await say(uid, f"📦 <b>{esc(p['name'])}</b>{desc}\n\n🔐 ye link <b>sirf aapke liye</b> hai, ek hi baar "
                          f"chalega aur {INVITE_TTL // 3600} ghante me expire ho jayega.",
                     kb([B("🔐 join private channel", url=link, style="success")]), protect=True, keep=True)
    if not sent:
        try:
            await bot.revoke_chat_invite_link(gid, link)
        except Exception:
            pass
        ex("UPDATE invites SET used=2 WHERE link=?", (link,))
        return await show(c, "⚠️ message nahi gaya (user ne bot block kiya hoga). link cancel kar diya.", after)
    if not owned(uid, pid):        # "my purchases" me add (price 0, taaki revenue report na bigde)
        ex("INSERT INTO purchases(user_id,product_id,price,method,ref,ts) VALUES(?,?,0,'admin',?,?)",
           (uid, pid, f"admin_{uid}_{pid}_{time.time_ns()}", int(time.time())))
    await show(c, f"✅ <b>{esc(p['name'])}</b> ka link <code>{uid}</code> ko bhej diya aur my purchases me add ho gaya.", after)


# ----- add product (with skip options) -----
SKIP = lambda: kb([B("⏭ skip", "x_skip", "primary")])  # noqa: E731


@adm.callback_query(F.data == "x_pnew")
async def x_pnew(c: CallbackQuery, state: FSMContext):
    await state.set_state(AS.name)
    await show(c, "➕ <b>add product</b>\n\nsend product <b>name</b>:", kb([B("❌ cancel", "x_cancel", "danger")]))
    await c.answer()


@adm.message(AS.name)
async def p_name(m: Message, state: FSMContext):
    if not m.text:
        return
    await state.update_data(name=m.text.strip())
    await state.set_state(AS.price)
    await show(m, "send the <b>offer price in ₹</b> (e.g. 49):")


@adm.message(AS.price)
async def p_price(m: Message, state: FSMContext):
    try:
        price = float(m.text.replace("₹", "").strip())
        assert price >= 0
    except Exception:
        return await show(m, "❌ send a valid price:")
    d = await state.get_data()
    nxt = (q("SELECT COALESCE(MAX(sort),0)+1 n FROM products", one=True)["n"])
    pid = ex("INSERT INTO products(name,price,active,sort) VALUES(?,?,0,?)", (d["name"], price, nxt)).lastrowid
    await state.update_data(pid=pid)
    await ask_mrp(m, state)


async def ask_mrp(ev, state):
    await state.set_state(AS.mrp)
    await show(ev, "send the <b>MRP / original price in ₹</b> (shown crossed-out next to the offer, e.g. 149) or skip:", SKIP())


@adm.message(AS.mrp)
async def p_mrp(m: Message, state: FSMContext):
    try:
        v = float(m.text.replace("₹", "").strip())
        assert v >= 0
    except Exception:
        return await show(m, "❌ send a valid price or press skip:", SKIP())
    ex("UPDATE products SET mrp=? WHERE id=?", (v, (await state.get_data())["pid"]))
    await ask_stars(m, state)


async def ask_stars(ev, state):
    await state.set_state(AS.stars)
    await show(ev, "send <b>price in ⭐ stars</b> (whole number) or skip:", SKIP())


@adm.message(AS.stars)
async def p_stars(m: Message, state: FSMContext):
    try:
        st = int(m.text)
        assert st >= 0
    except Exception:
        return await show(m, "❌ send a whole number or press skip:", SKIP())
    ex("UPDATE products SET stars=? WHERE id=?", (st, (await state.get_data())["pid"]))
    await ask_desc(m, state)


async def ask_desc(ev, state):
    await state.set_state(AS.desc)
    await show(ev, "send product <b>description</b> or skip:", SKIP())


@adm.message(AS.desc)
async def p_desc(m: Message, state: FSMContext):
    if not m.text:
        return
    ex("UPDATE products SET description=? WHERE id=?", (m.text.strip(), (await state.get_data())["pid"]))
    await ask_collect(m, state, "preview", "new")


def parse_link(text):
    """'label | https://url'  or just a url."""
    text = text.strip()
    if "|" in text:
        label, url = [x.strip() for x in text.split("|", 1)]
    else:
        label, url = DEFAULT_LINK_LABEL, text
    if not re.fullmatch(r"(https?://|tg://)\S+", url):
        return None
    return (label or DEFAULT_LINK_LABEL), url


async def ask_collect(ev, state, role, flow):
    d = await state.get_data()
    await state.set_state(AS.collect)
    await state.update_data(role=role, flow=flow)
    n = q("SELECT COUNT(*) n FROM media WHERE product_id=? AND role=?", (d["pid"], role), one=True)["n"]
    if role == "preview":
        ttl = max(1, int(float(get_s("preview_ttl"))) // 60)
        text = ("🖼 send <b>preview</b> items:\n"
                "• photos / videos (shown behind the 🖼 preview button)\n"
                "• links as <code>label | https://link</code> (user sees: ❤️‍🔥 Preview 👉 <b>label</b>, clickable), e.g.\n"
                "<code>Demo Video | https://t.me/xyz</code>\n"
                "(only a link = label becomes <b>Demo Video</b>)\n\n"
                f"photos/videos auto-delete from the user chat after {ttl} min.\n\n"
                f"added so far: {n}\npress done when finished" + (" or skip." if flow == "new" else "."))
        rows = [[B("✅ done", "x_done", "success")]]
        if flow == "new":
            rows[0].append(B("⏭ skip", "x_skip", "primary"))
    else:
        text = ("📤 send the <b>product content</b> users receive after buying: link / text, photo, video or file."
                f"\nsend as many as you need.\n\nadded so far: {n}\npress done when finished.")
        rows = [[B("✅ done", "x_done", "success")]]
    await show(ev, text, kb(*rows))


@adm.message(AS.collect)
async def collect(m: Message, state: FSMContext):
    d = await state.get_data()
    role = d["role"]
    caption = m.caption or ""
    if m.photo:
        kind, data = "photo", m.photo[-1].file_id
    elif m.video:
        kind, data = "video", m.video.file_id
    elif m.document:
        kind, data = "document", m.document.file_id
    elif m.text:
        if role == "preview":
            pl = parse_link(m.text)
            if not pl:
                return await m.answer(sc("❌ send the link as:  label | https://url"))
            kind, caption, data = "link", pl[0], pl[1]
        else:
            kind, data = "text", m.text
    else:
        return await m.answer(sc("❌ unsupported type"))
    if role == "preview" and kind == "document":
        return await m.answer(sc("❌ previews can be photo, video or link"))
    ex("INSERT INTO media(product_id,role,kind,data,caption) VALUES(?,?,?,?,?)",
       (d["pid"], role, kind, data, caption))
    n = q("SELECT COUNT(*) n FROM media WHERE product_id=? AND role=?", (d["pid"], role), one=True)["n"]
    await m.answer(sc(f"✅ added ({n} total). send more or press done."))


@adm.callback_query(F.data == "x_skip")
async def x_skip(c: CallbackQuery, state: FSMContext):
    cur = await state.get_state()
    if cur == AS.mrp.state:
        await ask_stars(c, state)
    elif cur == AS.stars.state:
        await ask_desc(c, state)
    elif cur == AS.desc.state:
        await ask_collect(c, state, "preview", "new")
    elif cur == AS.collect.state:
        await ask_collect(c, state, "content", "new")
    await c.answer()


@adm.callback_query(F.data == "x_done")
async def x_done(c: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    if not d.get("pid"):
        return await c.answer()
    pid, role, flow = d["pid"], d.get("role"), d.get("flow")
    toast = None
    if flow == "new" and role == "preview":
        await ask_collect(c, state, "content", "new")
    elif flow == "new" and role == "content":
        if not q("SELECT 1 FROM media WHERE product_id=? AND role='content'", (pid,), one=True):
            return await c.answer(sc("add at least one content item"), show_alert=True)
        ex("UPDATE products SET active=1 WHERE id=?", (pid,))
        await state.clear()
        await product_admin(c, pid)
        toast = "✅ product is live"
    else:
        await state.clear()
        await product_admin(c, pid)
    await c.answer(sc(toast) if toast else None)


# ----- manage products -----
@adm.callback_query(F.data == "x_prods")
async def x_prods(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = q("SELECT * FROM products ORDER BY sort, id")
    btns = [[B(f"{p['name']} • {inr(p['price'])}" + ("" if p["active"] else " (hidden)"),
               f"x_pv:{p['id']}", "primary")] for p in rows]
    if len(rows) > 1:
        btns.append([B("↕️ change product order", "x_rord", "success")])
    btns.append([B("🔙 admin menu", "x_menu", "danger")])
    await show(c, "📦 <b>manage products</b>\n\nproducts show to users in this same order.", kb(*btns))
    await c.answer()


async def reorder_view(ev):
    rows = q("SELECT * FROM products ORDER BY sort, id")
    btns = []
    for i, p in enumerate(rows):
        label = f"{i + 1}. {p['name']}" + ("" if p["active"] else " (hidden)")
        btns.append([B(label, f"x_pv:{p['id']}", "primary"),
                     B("⬆️", f"x_pmv:{p['id']}:up", "success"),
                     B("⬇️", f"x_pmv:{p['id']}:dn", "danger")])
    btns.append([B("🔙 back", "x_prods", "danger")])
    await show(ev, "↕️ <b>product order</b>\n\n⬆️ move up   ⬇️ move down\n"
                   "top of this list = top of the user's product list.", kb(*btns))


@adm.callback_query(F.data == "x_rord")
async def x_rord(c: CallbackQuery):
    await reorder_view(c)
    await c.answer()


@adm.callback_query(F.data.startswith("x_pmv:"))
async def x_pmv(c: CallbackQuery):
    _, pid, way = c.data.split(":")
    pid = int(pid)
    ids = [r["id"] for r in q("SELECT id FROM products ORDER BY sort, id")]
    if pid in ids:
        i = ids.index(pid)
        j = i - 1 if way == "up" else i + 1
        if 0 <= j < len(ids):
            ids[i], ids[j] = ids[j], ids[i]
            for n, x in enumerate(ids, 1):
                ex("UPDATE products SET sort=? WHERE id=?", (n, x))
        else:
            return await c.answer(sc("already at the top" if way == "up" else "already at the bottom"))
    await reorder_view(c)
    await c.answer()


async def product_admin(ev, pid):
    p = prod(pid)
    if not p:
        return await show(ev, "not found", BACK())
    cnt = lambda role: q("SELECT COUNT(*) n FROM media WHERE product_id=? AND role=?", (pid, role), one=True)["n"]  # noqa: E731
    text = (f"📦 <b>{esc(p['name'])}</b>  (id {pid})\n"
            f"💰 offer {inr(p['price'])}  /  mrp {inr(p['mrp']) if p['mrp'] else '-'}  /  ⭐ {p['stars'] or '-'}\n"
            f"📝 {esc(p['description']) or '-'}\n"
            f"🖼 previews & links: {cnt('preview')}   📤 content: {cnt('content')}\n"
            f"🔐 private group: <code>{p['group_id'] or 'not set'}</code>\n"
            f"status: {'live' if p['active'] else 'hidden'}")
    await show(ev, text, kb(
        [B("✏️ name", f"x_pe:{pid}:name", "primary"), B("✏️ price", f"x_pe:{pid}:price", "primary")],
        [B("✏️ mrp", f"x_pe:{pid}:mrp", "primary"), B("✏️ stars", f"x_pe:{pid}:stars", "primary")],
        [B("✏️ description", f"x_pe:{pid}:description", "primary"), B("🔐 private group", f"x_pg:{pid}", "primary")],
        [B("➕ previews / links", f"x_pm:{pid}:preview", "success"), B("🧹 clear", f"x_pclr:{pid}:preview", "danger")],
        [B("➕ content", f"x_pm:{pid}:content", "success"), B("🧹 clear", f"x_pclr:{pid}:content", "danger")],
        [B("👁 hide / show", f"x_ptog:{pid}", "primary")],
        [B("🔙 back", "x_prods", "danger")]))


@adm.callback_query(F.data.startswith("x_pv:"))
async def x_pv(c: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    if d.get("field") == "group":                 # picker keyboard was open -> bring the menu back
        await say(c.message.chat.id, "👌", main_kb(c.from_user.id))
    await product_admin(c, int(c.data.split(":")[1]))
    await c.answer()


# ----- private group menu (link + description + extra buttons) -----
async def group_admin(ev, pid):
    p = prod(pid)
    if not p:
        return await show(ev, "not found", BACK())
    if p["group_id"]:
        try:
            chat = await bot.get_chat(p["group_id"])
            who = esc(chat.title or chat.id)
            pub = f"\n🔗 https://t.me/{chat.username}" if getattr(chat, "username", None) else \
                "\n🔗 private — every buyer gets his own one-time link"
        except Exception:
            who, pub = "⚠️ not reachable (deleted / bot removed) — set a new one", ""
        grp = f"{who}\n🆔 <code>{p['group_id']}</code>{pub}"
    else:
        grp = "not set"
    try:
        btns = json.loads(p["group_btns"] or "[]")
    except Exception:
        btns = []
    bt = "\n".join(f"  {i + 1}. {esc(l)} → {esc(u)}" for i, (l, u) in enumerate(btns)) or "  -"
    text = (f"🔐 <b>private group</b> — {esc(p['name'])}\n\n"
            f"👥 {grp}\n\n📝 description:\n{esc(p['group_desc']) if p['group_desc'] else '-'}\n\n"
            f"🔘 extra buttons:\n{bt}")
    await show(ev, text, kb(
        [B("🔐 set / change group", f"x_pe:{pid}:group", "success")],
        [B("📝 description", f"x_pgd:{pid}", "primary"), B("🧹 clear", f"x_pgdc:{pid}", "danger")],
        [B("➕ add button", f"x_pgb:{pid}", "primary"), B("🧹 clear", f"x_pgbc:{pid}", "danger")],
        [B("👁 preview", f"x_pgp:{pid}", "primary")],
        [B("🔙 back", f"x_pv:{pid}", "danger")]))


@adm.callback_query(F.data.startswith("x_pg:"))
async def x_pg(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await group_admin(c, int(c.data.split(":")[1]))
    await c.answer()


@adm.callback_query(F.data.startswith("x_pgd:"))
async def x_pgd(c: CallbackQuery, state: FSMContext):
    pid = int(c.data.split(":")[1])
    await state.set_state(AS.pg_desc)
    await state.update_data(pid=pid)
    await show(c, await now_block(pid=pid, field="group_desc") + "\n\n📝 send the <b>description</b> buyers will see with the join link "
                  "(e.g. <i>welcome! join the group and read the rules</i>):",
               kb([B("❌ cancel", f"x_pg:{pid}", "danger")]))
    await c.answer()


@adm.message(AS.pg_desc, F.text)
async def got_pg_desc(m: Message, state: FSMContext):
    pid = (await state.get_data())["pid"]
    ex("UPDATE products SET group_desc=? WHERE id=?", (m.text.strip()[:600], pid))
    await state.clear()
    await group_admin(m, pid)


@adm.callback_query(F.data.startswith("x_pgdc:"))
async def x_pgdc(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    ex("UPDATE products SET group_desc='' WHERE id=?", (pid,))
    await group_admin(c, pid)
    await c.answer(sc("cleared"))


@adm.callback_query(F.data.startswith("x_pgb:"))
async def x_pgb(c: CallbackQuery, state: FSMContext):
    pid = int(c.data.split(":")[1])
    await state.set_state(AS.pg_btn)
    await state.update_data(pid=pid)
    await show(c, await now_block(pid=pid, field="group_btns") + "\n\n➕ send the button as:\n<code>button text | link</code>\n\nexample:\n"
                  "<code>📢 Please join update channel | https://t.me/yourchannel</code>\n\n(max 5 buttons)",
               kb([B("❌ cancel", f"x_pg:{pid}", "danger")]))
    await c.answer()


@adm.message(AS.pg_btn, F.text)
async def got_pg_btn(m: Message, state: FSMContext):
    pid = (await state.get_data())["pid"]
    if "|" not in m.text:
        return await show(m, "❌ format: <code>button text | link</code> — try again:")
    label, url = (x.strip() for x in m.text.split("|", 1))
    if url.startswith(("t.me/", "telegram.me/")):
        url = "https://" + url
    if not label or not url.startswith(("http://", "https://", "tg://")):
        return await show(m, "❌ link must start with https:// or t.me/ — try again:")
    p = prod(pid)
    try:
        btns = json.loads(p["group_btns"] or "[]")
    except Exception:
        btns = []
    if len(btns) >= 5:
        return await show(m, "❌ max 5 buttons. clear some first.", kb([B("🔙 back", f"x_pg:{pid}", "danger")]))
    btns.append([label[:60], url])
    ex("UPDATE products SET group_btns=? WHERE id=?", (json.dumps(btns, ensure_ascii=False), pid))
    await state.clear()
    await group_admin(m, pid)


@adm.callback_query(F.data.startswith("x_pgbc:"))
async def x_pgbc(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    ex("UPDATE products SET group_btns='' WHERE id=?", (pid,))
    await group_admin(c, pid)
    await c.answer(sc("cleared"))


@adm.callback_query(F.data.startswith("x_pgp:"))
async def x_pgp(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    p = prod(pid)
    rows = [[B("🔐 join private group", "x_pgn", "success")]] + group_buttons(p)
    await say(c.message.chat.id, "👁 <b>preview</b> (what the buyer sees):\n\n" + group_msg_text(p), kb(*rows))
    await c.answer()


@adm.callback_query(F.data == "x_pgn")
async def x_pgn(c: CallbackQuery):
    await c.answer(sc("preview only"), show_alert=True)


@adm.callback_query(F.data.startswith("x_ptog:"))
async def x_ptog(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    ex("UPDATE products SET active=1-active WHERE id=?", (pid,))
    await product_admin(c, pid)
    await c.answer()


@adm.callback_query(F.data.startswith("x_pclr:"))
async def x_pclr(c: CallbackQuery):
    _, pid, role = c.data.split(":")
    ex("DELETE FROM media WHERE product_id=? AND role=?", (int(pid), role))
    await product_admin(c, int(pid))
    await c.answer(sc("cleared"))


@adm.callback_query(F.data.startswith("x_pm:"))
async def x_pm(c: CallbackQuery, state: FSMContext):
    _, pid, role = c.data.split(":")
    await state.update_data(pid=int(pid))
    await ask_collect(c, state, role, "edit")
    await c.answer()


FIELD_HINT = {
    "name": "send the new <b>name</b>:",
    "price": "send the new <b>offer price</b> in ₹:",
    "mrp": "send the new <b>MRP</b> in ₹ (0 to remove):",
    "stars": "send the new <b>stars price</b> (0 to remove):",
    "description": "send the new <b>description</b>:",
    "group": ("🔐 <b>private group / channel</b>\n\n"
              "tap <b>select group</b> or <b>select channel</b> in the keyboard below and pick it from your list "
              "(telegram will also ask to add the bot as admin with the 'invite users' right).\n\n"
              "or send its numeric ID / forward a message from the channel.\nsend 0 to remove."),
}


CANCEL_TXT = sc("❌ Cancel")


def group_pick_kb():
    rights = ChatAdministratorRights(
        is_anonymous=False, can_manage_chat=True, can_delete_messages=False, can_manage_video_chats=False,
        can_restrict_members=False, can_promote_members=False, can_change_info=False, can_invite_users=True,
        can_post_stories=False, can_edit_stories=False, can_delete_stories=False)
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=sc("👥 select group"),
                        request_chat=KeyboardButtonRequestChat(request_id=1, chat_is_channel=False,
                                                               bot_administrator_rights=rights))],
        [KeyboardButton(text=sc("📢 select channel"),
                        request_chat=KeyboardButtonRequestChat(request_id=2, chat_is_channel=True,
                                                               bot_administrator_rights=rights))],
        [KeyboardButton(text=CANCEL_TXT)]], resize_keyboard=True)


@adm.callback_query(F.data.startswith("x_pe:"))
async def x_pe(c: CallbackQuery, state: FSMContext):
    _, pid, field = c.data.split(":")
    if field not in FIELD_HINT:
        return await c.answer()
    await state.set_state(AS.field)
    await state.update_data(pid=int(pid), field=field)
    await show(c, await now_block(pid=int(pid), field=field) + "\n\n" + FIELD_HINT[field], kb([B("❌ cancel", f"x_pv:{pid}", "danger")]))
    if field == "group":
        await bot.send_message(c.message.chat.id, sc("👇 pick it with a button below"), reply_markup=group_pick_kb())
    await c.answer()


async def save_group(m: Message, state: FSMContext, pid: int, gid: int):
    warn = ""
    if gid != 0:
        try:
            chat = await bot.get_chat(gid)
            me = await bot.get_me()
            mem = await bot.get_chat_member(gid, me.id)
            if mem.status not in ("administrator", "creator") or \
                    (mem.status == "administrator" and not getattr(mem, "can_invite_users", False)):
                warn = "\n\n⚠️ bot is not admin with the 'invite users' right there — fix this or invites will fail."
            warn = f"\n(linked to: {esc(chat.title)})" + warn
        except Exception as e:
            return await show(m, f"❌ cannot access that chat. add the bot as admin there first, then pick it again.\n"
                                 f"<code>{esc(e)[:150]}</code>")
    ex("UPDATE products SET group_id=? WHERE id=?", (gid, pid))
    await state.clear()
    await m.answer(sc("✅ private group updated." + warn), reply_markup=main_kb(m.from_user.id))
    await group_admin(m, pid)


@adm.message(AS.field, F.chat_shared)
async def got_chat_shared(m: Message, state: FSMContext):
    d = await state.get_data()
    if d.get("field") == "group":
        await save_group(m, state, d["pid"], m.chat_shared.chat_id)


@adm.message(AS.field)
async def got_field(m: Message, state: FSMContext):
    d = await state.get_data()
    f, pid = d["field"], d["pid"]
    if f == "group":
        if m.text and m.text.strip() == CANCEL_TXT:
            await state.clear()
            await m.answer(sc("👌"), reply_markup=main_kb(m.from_user.id))
            return await group_admin(m, pid)
        fo = m.forward_origin
        gid = None
        if fo is not None and getattr(fo, "type", "") == "channel":
            gid = fo.chat.id
        elif fo is not None and getattr(fo, "type", "") == "chat":
            gid = fo.sender_chat.id
        elif m.text and m.text.strip().lstrip("-").isdigit():
            gid = int(m.text.strip())
        if gid is None:
            return await show(m, "❌ pick it with the buttons, send a numeric chat ID, forward a channel message, or send 0:")
        return await save_group(m, state, pid, gid)
    try:
        if f in ("price", "mrp"):
            val = float(m.text.replace("₹", "").strip())
            assert val >= 0
        elif f == "stars":
            val = int(m.text)
            assert val >= 0
        else:
            val = m.text.strip()
    except Exception:
        return await show(m, "❌ invalid value, try again:")
    ex(f"UPDATE products SET {f}=? WHERE id=?", (val, pid))   # f is validated against FIELD_HINT
    await state.clear()
    await product_admin(m, pid)


# ----- manual payments (approve / reject) -----
@adm.callback_query(F.data == "x_mpend")
async def x_mpend(c: CallbackQuery):
    rows = q("SELECT * FROM manual_payments WHERE status='pending' ORDER BY id")
    if not rows:
        await show(c, "🧾 no pending manual payments.", BACK())
    else:
        btns = [[B(f"#{r['id']} • {inr(r['amount'])} • {r['utr']}", f"x_mv:{r['id']}", "primary")] for r in rows]
        btns.append([B("🔙 admin menu", "x_menu", "danger")])
        await show(c, "🧾 <b>pending manual payments</b>\n\ntap one to review 👇", kb(*btns))
    await c.answer()


@adm.callback_query(F.data.startswith("x_mv:"))
async def x_mv(c: CallbackQuery):
    mp = q("SELECT * FROM manual_payments WHERE id=?", (int(c.data.split(":")[1]),), one=True)
    if mp:
        await send_mp_card(c.message.chat.id, mp)
    await c.answer()


@adm.callback_query(F.data.startswith("x_mpp:"))
async def x_mpp(c: CallbackQuery):
    mid = int(c.data.split(":")[1])
    mp = q("SELECT * FROM manual_payments WHERE id=?", (mid,), one=True)
    if not mp or mp["status"] != "pending":
        return await c.answer(sc("already handled"), show_alert=True)
    if not proof_targets() and not proof_flag(mp):
        return await c.answer(sc("set the proof channel first: admin panel > settings > proof channels"), show_alert=True)
    ex("UPDATE manual_payments SET proof_post=? WHERE id=?", (0 if proof_flag(mp) else 1, mid))
    mp = q("SELECT * FROM manual_payments WHERE id=?", (mid,), one=True)
    try:
        await c.message.edit_reply_markup(reply_markup=mp_kb(mp))
    except Exception as e:
        log.warning("proof toggle edit: %s", e)
    await c.answer(sc("will auto post in proof channel" if proof_flag(mp) else "will NOT post in proof channel"))


@adm.callback_query(F.data.startswith("x_ma:"))
async def x_ma(c: CallbackQuery):
    _, mid, okf = c.data.split(":")
    mid, ok = int(mid), okf == "1"
    st = "approved" if ok else "rejected"
    if not ex("UPDATE manual_payments SET status=?, reviewer=? WHERE id=? AND status='pending'",
              (st, c.from_user.id, mid)).rowcount:
        try:                                     # kisi aur admin ne action le liya -> ye card hata do
            await c.message.delete()
        except Exception:
            pass
        ex("DELETE FROM mp_cards WHERE chat_id=? AND message_id=?", (c.message.chat.id, c.message.message_id))
        return await c.answer(sc("already handled by another admin"), show_alert=True)
    mp = q("SELECT * FROM manual_payments WHERE id=?", (mid,), one=True)
    if c.message:                                # so a swipe-reply on this card reaches the user
        ex("INSERT OR IGNORE INTO mp_cards(chat_id,message_id,mp_id) VALUES(?,?,?)",
           (c.message.chat.id, c.message.message_id, mid))
    for r in q("SELECT chat_id, message_id FROM mp_cards WHERE mp_id=?", (mid,)):
        if c.message and r["chat_id"] == c.message.chat.id and r["message_id"] == c.message.message_id:
            continue                             # jisne action liya uska card rahe
        try:
            await bot.delete_message(r["chat_id"], r["message_id"])
        except Exception:
            pass
        ex("DELETE FROM mp_cards WHERE chat_id=? AND message_id=?", (r["chat_id"], r["message_id"]))
    bg(log_manual_update(mid, st, c.from_user.full_name))
    line = ("✅ approved" if ok else "❌ rejected") + f" by {esc(c.from_user.full_name)}"
    line += "\n↩️ swipe-reply (reply) to this card anytime to send a message to the user"
    try:
        await c.message.edit_caption(caption=sc(mp_caption(mp, line)), reply_markup=None)
    except Exception as e:
        log.warning("edit caption fail: %s", e)
    if ok:
        if mp["kind"] == "wallet":
            ex("UPDATE users SET balance=balance+? WHERE id=?", (mp["amount"], mp["user_id"]))
            await say(mp["chat_id"], f"✅ <b>payment approved!</b>\n👛 {inr(mp['amount'])} added to wallet.\n"
                                     f"balance: {inr(balance_of(mp['user_id']))}")
        else:
            await fulfil(mp["user_id"], mp["chat_id"], mp["product_id"], mp["amount"], "manual",
                         mp["coupon_id"], ref=f"manual-{mid}")
            if proof_flag(mp):                       # auto post in proof channel (masked id + blurred screenshot)
                bg(_proof_notify(mid, c.message.chat.id))
    else:
        sr = support_btn_row()
        txt = (f"❌ <b>payment #{mid} rejected</b>\n\n"
               "🇮🇳 <b>हिंदी:</b> अगर आपने सच में payment किया है तो आप टेंशन न लें। "
               "नीचे <b>Support</b> बटन पर क्लिक करके हमसे बात करें — आपकी problem solve हो जाएगी। 🙏\n\n"
               "🇬🇧 <b>English:</b> if you have really made the payment, please don't worry. "
               "tap the <b>Support</b> button below and talk to us — your issue will be resolved. 🙏")
        if not sr:
            txt += "\n\n⚠️ support link is not set yet — please contact the admin."
        await say(mp["chat_id"], txt, kb(sr) if sr else None, ttl=86400)
    await c.answer(sc(st))


# ----- payment settings + settings -----
def mask(k):
    return (k[:4] + "••••" + k[-3:]) if len(k) > 8 else ("not set" if not k else "••••")


# ----- stars (telegram stars) settings -----
async def bot_star_balance():
    """Bot's Telegram Stars balance, or None if this aiogram / Bot API version can't tell."""
    fn = getattr(bot, "get_my_star_balance", None)
    if fn is None:
        return None
    try:
        r = await fn()
        return getattr(r, "amount", None)
    except Exception as e:
        log.warning("star balance fail: %s", e)
        return None


async def stars_view(ev):
    me = await bot.get_me()
    bal = await bot_star_balance()
    tot = q("SELECT COALESCE(SUM(stars),0) s, COUNT(*) n FROM stars_payments", one=True)
    rows = q("SELECT sp.*, u.name uname, p.name pname FROM stars_payments sp "
             "LEFT JOIN users u ON u.id=sp.user_id LEFT JOIN products p ON p.id=sp.product_id "
             "ORDER BY sp.ts DESC LIMIT 10")
    text = ("⭐ <b>stars settings</b>\n\n"
            f"status: {tick(get_s('stars_on'))}\n"
            f"bot: @{esc(me.username)} • <code>{me.id}</code>\n"
            f"bot stars balance: <b>{bal if bal is not None else 'see below'}</b>\n"
            f"received via this bot: <b>⭐ {tot['s']}</b> • {tot['n']} payments\n"
            f"stars log channel: <code>{esc(get_s('log_stars') or 'not set (owners get a message)')}</code>\n\n"
            "<b>where do the stars go?</b>\n"
            "telegram stars are paid to <b>this bot's own balance</b>, which belongs to the account that "
            "owns the bot in @BotFather. there is no id to set in code. to see / withdraw them, open the bot "
            "owner account → Settings → <b>My Stars</b> (bot balance), or the bot's profile → balance. "
            "the product link is sent only <b>after</b> telegram confirms the stars were received.\n")
    if rows:
        text += "\n<b>last star payments</b>\n"
        for r in rows:
            line = (f"{ist(r['ts'], '%d %b %I:%M %p')} • {esc((r['uname'] or '?')[:16])} "
                    f"(<code>{r['user_id']}</code>) • {esc(r['pname'] or '?')} • ⭐{r['stars']}\n")
            if len(text) + len(line) > 3800:
                break
            text += line
    await show(ev, text, kb(
        [B(f"⭐ stars payment: {tick(get_s('stars_on'))}", "x_tog:stars_on", "success")],
        [B("📣 stars log channel", "x_set:log_stars", "primary")],
        [B("🔙 payment settings", "x_pay", "danger")]))


@adm.callback_query(F.data == "x_stars")
async def x_stars(c: CallbackQuery):
    await stars_view(c)
    await c.answer()


async def pay_view(ev):
    mode = get_s("pay_mode")
    text = ("💳 <b>payment settings</b>\n\n"
            f"mode: <b>{'🤖 auto (minorupi api)' if mode == 'auto' else '🧾 manual (utr + screenshot)'}</b>\n\n"
            "<b>auto — api</b>\n"
            f"base url:\n<code>{esc(get_s('base_url'))}</code>\n"
            f"api key: <code>{esc(mask(get_s('api_key')))}</code>\n"
            f"status endpoint:\n<code>{esc(get_s('status_path'))}</code>\n\n"
            "<b>manual</b>\n"
            f"upi id: <code>{esc(get_s('manual_upi') or 'not set')}</code>\n"
            f"payee name: <code>{esc(get_s('manual_name') or 'not set')}</code>\n"
            f"qr image: {'✅ uploaded' if get_s('manual_qr') else '❌ not set'}\n"
            f"qr description: <code>{esc((get_s('manual_desc') or 'not set')[:80])}</code>\n\n"
            "<b>2nd upi</b> (sirf 'qr not working' dabane par dikhta hai)\n"
            f"upi id: <code>{esc(get_s('manual_upi2') or 'not set')}</code>\n"
            f"payee name: <code>{esc(get_s('manual_name2') or 'same as upi 1')}</code>\n"
            f"qr image: {'✅ uploaded' if get_s('manual_qr2') else '❌ not set'}\n\n"
            "<b>utr auto-detect</b>\n"
            f"auto detect from screenshot: {tick(get_s('auto_utr'))}\n"
            f"ocr api key: <code>{esc(mask(get_s('ocr_key')) if get_s('ocr_key') else 'not set (demo key)')}</code>\n"
            f"gemini api key (backup reader): <code>{esc(mask(get_s('gemini_key')) if get_s('gemini_key') else 'not set')}</code>\n"
            f"\"what is utr\" button: {tick(get_s('utr_help'))}\n"
            f"utr help text: <code>{esc((get_s('utr_help_text') or 'default')[:80])}</code>\n\n"
            "<b>log channels</b>\n"
            f"manual payments: <code>{esc(get_s('log_manual') or 'not set')}</code>\n"
            f"auto payments: <code>{esc(get_s('log_auto') or 'not set')}</code>")
    other = "manual" if mode == "auto" else "auto"
    await show(ev, text, kb(
        [B(f"🔀 switch to {other} mode", "x_tog:pay_mode", "success")],
        [B("🌐 base url", "x_set:base_url", "primary"), B("🔑 api key", "x_set:api_key", "primary")],
        [B("🔎 status endpoint", "x_set:status_path", "primary")],
        [B("🏦 upi id", "x_set:manual_upi", "primary"), B("👤 payee name", "x_set:manual_name", "primary")],
        [B("🖼 manual qr image", "x_set:manual_qr", "primary")],
        [B("📝 qr description", "x_set:manual_desc", "primary")],
        [B("🏦 2nd upi id", "x_set:manual_upi2", "success"), B("👤 2nd name", "x_set:manual_name2", "success")],
        [B("🖼 2nd qr image", "x_set:manual_qr2", "success")],
        [B(f"🤖 auto utr detect: {tick(get_s('auto_utr'))}", "x_tog:auto_utr", "success"),
         B("🔑 ocr key", "x_set:ocr_key", "primary")],
        [B("🧠 gemini key (backup)", "x_set:gemini_key", "primary")],
        [B(f"❓ utr help button: {tick(get_s('utr_help'))}", "x_tog:utr_help", "success"),
         B("✏️ utr help text", "x_set:utr_help_text", "primary")],
        [B(f"⭐ telegram stars: {tick(get_s('stars_on'))}", "x_stars", "success")],
        [B("📣 manual log channel", "x_set:log_manual", "primary"),
         B("📣 auto log channel", "x_set:log_auto", "primary")],
        [B("🔙 admin menu", "x_menu", "danger")]))


def tick(v):
    return "✅ on" if v == "1" else "❌ off"


async def settings_view(ev):
    text = ("⚙️ <b>settings</b>\n\n"
            f"support link: <code>{esc(get_s('support_link') or 'not set')}</code>\n"
            f"proof link: <code>{esc(get_s('proof_link') or 'not set')}</code>\n"
            f"referral bonus: <code>{get_s('referral_bonus')}</code> ₹\n"
            f"preview auto-delete: <code>{get_s('preview_ttl')}</code> sec\n"
            f"proof channels: <code>{len(proof_targets()) or 'not set'}</code> • auto post: {tick(get_s('proof_auto'))}\n"
            f"proof footer: <code>{'set' if (get_s('proof_footer') or '').strip() else 'not set'}</code>\n"
            f"reaction emojis: {esc(get_s('react_emojis'))}\n"
            f"support button under payment page: {tick(get_s('qr_support'))}\n"
            f"no save / no forward on content: {tick(get_s('protect'))}")
    await show(ev, text, kb(
        [B("🆘 support link", "x_set:support_link", "primary")],
        [B("🧾 proof link", "x_set:proof_link", "primary")],
        [B("🎁 referral bonus", "x_set:referral_bonus", "primary")],
        [B("🖼 preview delete time", "x_set:preview_ttl", "primary")],
        [B(f"📣 proof channels ({len(proof_targets())})", "x_prf", "primary"),
         B(f"🤖 auto post: {tick(get_s('proof_auto'))}", "x_tog:proof_auto", "success")],
        [B("📝 proof footer", "x_set:proof_footer", "primary")],
        [B("😀 reaction emojis", "x_set:react_emojis", "primary")],
        [B(f"🆘 support under qr: {tick(get_s('qr_support'))}", "x_tog:qr_support", "success")],
        [B(f"🔒 protect content: {tick(get_s('protect'))}", "x_tog:protect", "success")],
        [B("🔞 18+ disclaimer", "x_age", "primary")],
        [B("🔙 admin menu", "x_menu", "danger")]))


@adm.callback_query(F.data == "x_age")
async def x_age(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.message.answer(age_text(), disable_web_page_preview=True, reply_markup=kb(
        [age_button("x_agenoop")],                                   # preview
        [B("🔴 disclaimer: off" if get_s("age_on") == "0" else "🟢 disclaimer: on", "x_ageon",
           "danger" if get_s("age_on") == "0" else "success")],
        [B("✏️ change text", "x_set:age_text", "success")],
        [B("🔤 change button name", "x_set:age_btn", "success")],
        [B("♻️ reset default", "x_agereset", "danger")],
        [B("🔙 back", "x_settings", "danger")]))
    await c.answer()


@adm.callback_query(F.data == "x_agenoop")
async def x_agenoop(c: CallbackQuery):
    await c.answer("preview")


@adm.callback_query(F.data == "x_ageon")
async def x_ageon(c: CallbackQuery, state: FSMContext):
    set_s("age_on", "1" if get_s("age_on") == "0" else "0")
    try:
        await c.message.delete()
    except Exception:
        pass
    await x_age(c, state)


@adm.callback_query(F.data == "x_agereset")
async def x_agereset(c: CallbackQuery, state: FSMContext):
    set_s("age_text", "")
    set_s("age_btn", "")
    await x_age(c, state)


async def prf_view(ev):
    ids = proof_targets()
    lines = "\n".join(f"{i + 1}. <code>{esc(str(t))}</code>" for i, t in enumerate(ids)) or "none yet"
    rows = [[B(f"🗑 remove {i + 1}: {str(t)[:22]}", f"x_prfd:{i}", "danger")] for i, t in enumerate(ids)]
    rows += [[B("➕ add proof channel", "x_set:proof_channel", "success")], [B("🔙 back", "x_settings", "danger")]]
    await show(ev, f"📣 <b>proof channels</b> ({len(ids)})\n\napproved purchases are posted in <b>all</b> these channels.\n\n{lines}",
               kb(*rows))


@adm.callback_query(F.data == "x_prf")
async def x_prf(c: CallbackQuery):
    await prf_view(c)
    await c.answer()


@adm.callback_query(F.data.startswith("x_prfd:"))
async def x_prfd(c: CallbackQuery):
    ids = proof_targets()
    i = int(c.data.split(":")[1])
    if 0 <= i < len(ids):
        ids.pop(i)
        set_s("proof_channel", ",".join(str(t) for t in ids))
    await prf_view(c)
    await c.answer(sc("removed"))


@adm.callback_query(F.data == "x_pay")
async def x_pay(c: CallbackQuery):
    await pay_view(c)
    await c.answer()


@adm.callback_query(F.data == "x_settings")
async def x_settings(c: CallbackQuery):
    await settings_view(c)
    await c.answer()


TOGGLES = {"pay_mode": ("auto", "manual"), "qr_support": ("1", "0"), "protect": ("1", "0"),
           "auto_utr": ("1", "0"), "utr_help": ("1", "0"), "stars_on": ("1", "0"),
           "proof_auto": ("1", "0")}


@adm.callback_query(F.data.startswith("x_tog:"))
async def x_tog(c: CallbackQuery):
    parts = c.data.split(":")
    key = parts[1]
    if key not in TOGGLES:
        return await c.answer()
    a, b = TOGGLES[key]
    set_s(key, b if get_s(key) == a else a)
    if key == "stars_on" and len(parts) > 2 and parts[2] == "m":     # toggled from the main admin panel
        await show(c, "🛠 <b>admin panel</b>", admin_kb(c.from_user.id))
        return await c.answer(sc("⭐ stars payment ON" if get_s(key) == "1" else "⭐ stars payment OFF"))
    if key == "stars_on":
        await stars_view(c)
    else:
        await (pay_view(c) if key in ("pay_mode", "auto_utr", "utr_help") else settings_view(c))
    await c.answer()


SET_HINT = {
    "base_url": "e.g. https://minorupi.onrender.com", "api_key": "paste your API key",
    "status_path": "e.g. /api/v1/orders/{order_id}", "support_link": "e.g. https://t.me/username",
    "proof_link": "proof channel / post link, e.g. https://t.me/yourproofs  (send 0 to remove)",
    "referral_bonus": "amount in ₹", "preview_ttl": "seconds (600 = 10 min)",
    "manual_upi": "e.g. name@bank", "manual_name": "name shown in the upi app",
    "manual_qr": "send your payment QR as a PHOTO (used if no upi id is set)",
    "manual_desc": "text shown under the QR (max 400 chars). send 0 to remove",
    "manual_upi2": "2nd upi id, e.g. name@bank. send 0 to remove",
    "manual_name2": "payee name for 2nd upi (0 = same as upi 1)",
    "manual_qr2": "send 2nd QR as a PHOTO (used only if no 2nd upi id). send text 0 to remove",
    "ocr_key": "ocr.space API key (free at ocr.space/ocrapi/freekey). send 0 to remove",
    "gemini_key": "Google Gemini API key (free at aistudio.google.com/apikey) - backup screenshot reader. send 0 to remove",
    "log_manual": "channel id (-100...) or @username, bot must be admin there. you can also forward any post from the channel. send 0 to remove",
    "log_auto": "channel id (-100...) or @username, bot must be admin there. you can also forward any post from the channel. send 0 to remove",
    "proof_channel": "add a proof channel: id (-100...) or @username, bot must be admin there. you can also forward any post from the channel. you can add more than one. send 0 to remove ALL",
    "age_text": "disclaimer text bhejo (links / bold rahenge, max 3000 chars). send 0 for default",
    "age_btn": "button ka naam (max 60 chars). send 0 for default",
    "proof_footer": "extra text shown at the bottom of every proof post (max 500 chars). bold / links are kept. send 0 to remove",
    "react_emojis": "send up to 3 emojis separated by space, e.g.  👍 🔥 ❤️",
    "log_stars": "channel id (-100...) or @username for STARS payment logs, bot must be admin there. you can also forward any post from the channel. send 0 to remove",
    "utr_help_text": "text shown when user taps 'What is UTR?' - or send a https:// link to open it instead. send 0 for default",
}
PAY_KEYS = {"manual_upi2", "manual_name2", "manual_qr2", "base_url", "api_key", "status_path", "manual_upi", "manual_name", "manual_qr",
            "manual_desc", "ocr_key", "gemini_key", "utr_help_text", "auto_utr", "utr_help", "log_manual", "log_auto"}
LOG_KEYS = ("log_manual", "log_auto", "log_stars", "backup_channel", "proof_channel")


async def set_log_channel(m: Message, state: FSMContext, key: str, val: str):
    if val == "0":
        set_s(key, "")
        await state.clear()
        return await show(m, "✅ all proof channels removed." if key == "proof_channel" else "✅ log channel removed.",
                          back_for(key))
    fchat = getattr(getattr(m, "forward_origin", None), "chat", None)
    if fchat:
        target = fchat.id
    elif re.fullmatch(r"-?\d+", val):
        target = int(val)
    elif re.fullmatch(r"@?[A-Za-z]\w{4,}", val):
        target = val if val.startswith("@") else "@" + val
    else:
        return await show(m, "❌ send a channel id like <code>-1001234567890</code>, an @username, "
                             "or forward a post from the channel:")
    label = {"log_manual": "manual", "log_auto": "auto", "log_stars": "stars",
             "backup_channel": "backup", "proof_channel": "proof"}.get(key, "payment")
    try:
        if key == "backup_channel":
            tm = await bot.send_message(target, sc("✅ <b>backup channel connected</b>\n"
                                                   f"database backup will be uploaded here every {BACKUP_CHANNEL_HOURS} hours."))
        else:
            tm = await bot.send_message(target, sc(
                "✅ <b>proof channel connected</b>\napproved purchases will be posted here (privacy-safe)."
                if key == "proof_channel" else
                f"✅ <b>log channel connected</b>\n{label} payments will be logged here."))
    except Exception as e:
        return await show(m, "❌ could not post in that channel. add the bot as <b>admin</b> there "
                             f"(with post permission) and try again.\n<code>{esc(str(e))[:150]}</code>")
    await state.clear()
    if key == "proof_channel":                              # list me add (ek se zyada channel)
        ids = [str(t) for t in proof_targets()]
        if str(tm.chat.id) not in ids:
            ids.append(str(tm.chat.id))
        set_s(key, ",".join(ids))
        return await show(m, f"✅ proof channel added. total: {len(ids)}", back_for(key))
    set_s(key, str(tm.chat.id))
    await show(m, f"✅ {label} channel saved.", back_for(key))


@adm.callback_query(F.data.startswith("x_set:"))
async def x_set(c: CallbackQuery, state: FSMContext):
    key = c.data.split(":")[1]
    if key not in SET_HINT:
        return await c.answer()
    await state.set_state(AS.setting)
    await state.update_data(key=key)
    await show(c, f"{await now_block(key=key)}\n\nsend new value for <b>{key}</b>\n<code>{esc(SET_HINT[key])}</code>",
               kb([B("❌ cancel", "x_cancel", "danger")]))
    await c.answer()


def back_for(key):
    if key in ("age_text", "age_btn"):
        return kb([B("🔙 back", "x_age", "danger")])
    if key == "log_stars":
        return kb([B("🔙 back", "x_stars", "danger")])
    if key == "backup_channel":
        return kb([B("🔙 back", "x_bk", "danger")])
    if key == "proof_channel":
        return kb([B("🔙 back", "x_prf", "danger")])
    return kb([B("🔙 back", "x_pay" if key in PAY_KEYS else "x_settings", "danger")])


@adm.message(AS.setting, F.photo)
async def got_setting_photo(m: Message, state: FSMContext):
    key = (await state.get_data()).get("key")
    if not key:                                   # purana / adhoora setting step
        await state.clear()
        return await show(m, "❌ setting ka step expire ho gaya. settings se dobara chuno.",
                          kb([B("🔙 admin menu", "x_menu", "danger")]))
    if key in LOG_KEYS:
        return await set_log_channel(m, state, key, (m.caption or "").strip())
    if key not in ("manual_qr", "manual_qr2"):
        return await show(m, "❌ send text for this setting.")
    set_s(key, m.photo[-1].file_id)
    await state.clear()
    await show(m, "✅ qr image saved.", back_for(key))


@adm.message(AS.setting)
async def got_setting(m: Message, state: FSMContext):
    key = (await state.get_data()).get("key")
    if not key:                                   # purana / adhoora setting step
        await state.clear()
        return await show(m, "❌ setting ka step expire ho gaya. settings se dobara chuno.",
                          kb([B("🔙 admin menu", "x_menu", "danger")]))
    val = (m.text or "").strip()
    if key in LOG_KEYS:
        return await set_log_channel(m, state, key, val)
    if not val:
        return
    if key in ("age_text", "age_btn"):
        new = "" if val == "0" else (m.html_text.strip() if key == "age_text" else val)
        if len(val) > (3000 if key == "age_text" else 60):
            return await show(m, "❌ bahut lamba hai, chhota bhejo:")
        set_s(key, new)
        await state.clear()
        return await show(m, "✅ saved.", back_for(key))
    if key == "proof_footer":
        if val == "0":
            set_s(key, "")
            await state.clear()
            return await show(m, "✅ proof footer removed.", back_for(key))
        h = (getattr(m, "html_text", None) or val).strip()
        if _plain_len(h) > 500:
            return await show(m, "❌ too long. max 500 characters:")
        set_s(key, h)
        await state.clear()
        return await show(m, "✅ proof footer saved. it will be added at the bottom of every proof post:\n\n" + h,
                          back_for(key))
    if key in ("manual_qr", "manual_qr2"):
        if key == "manual_qr2" and val == "0":
            set_s(key, "")
            await state.clear()
            return await show(m, "✅ 2nd qr image removed.", back_for(key))
        return await show(m, "❌ please send the QR as a <b>photo</b>.")
    if key in ("manual_upi2", "manual_name2") and val == "0":
        set_s(key, "")
        await state.clear()
        return await show(m, f"✅ {key} removed.", back_for(key))
    if key == "react_emojis":
        toks = [t for t in val.split() if not re.fullmatch(r"[A-Za-z0-9]+", t) and len(t) <= 12][:3]
        if not toks:
            return await show(m, "❌ send 1 to 3 emojis separated by space, e.g. 👍 🔥 ❤️")
        set_s(key, " ".join(toks))
        await state.clear()
        return await show(m, f"✅ reaction emojis saved: {' '.join(toks)}", back_for(key))
    if key in ("referral_bonus", "preview_ttl"):
        try:
            assert float(val) >= 0
        except Exception:
            return await show(m, "❌ send a valid number:")
    if key == "base_url":
        val = val.rstrip("/")
    if key == "status_path" and "{order_id}" not in val:
        return await show(m, "❌ endpoint must contain <code>{order_id}</code>")
    if key in ("manual_desc", "ocr_key", "gemini_key", "utr_help_text") and val == "0":
        set_s(key, "")
        await state.clear()
        return await show(m, f"✅ {key} cleared.", back_for(key))
    if key == "manual_desc" and len(val) > 400:
        return await show(m, "❌ too long. max 400 characters:")
    if key == "utr_help_text" and len(val) > 3000:
        return await show(m, "❌ too long. max 3000 characters:")
    if key == "proof_link" and val == "0":
        set_s(key, "")
        await state.clear()
        return await show(m, "✅ proof link removed.", back_for(key))
    if key in ("support_link", "proof_link"):
        if val.startswith(("t.me/", "telegram.me/")):
            val = "https://" + val
        if val.startswith("@"):
            val = "https://t.me/" + val[1:]
        if not re.match(r"^(https?://|tg://)\S+$", val):
            return await show(m, "❌ send a valid link (https://t.me/username) or @username:")
    if key in ("manual_upi", "manual_upi2") and not re.fullmatch(r"[\w.\-]+@[\w.\-]+", val):
        return await show(m, "❌ send a valid UPI id like <code>name@bank</code>:")
    set_s(key, val)
    await state.clear()
    if key in ("api_key", "ocr_key", "gemini_key"):          # don't leave the key sitting in chat
        try:
            await m.delete()
        except Exception:
            pass
    await show(m, f"✅ <b>{key}</b> updated.", back_for(key))


# ----- edit se pehle: current value dikhao, naya value confirm karao -----
SECRET_KEYS = ("api_key", "ocr_key", "gemini_key")
HTML_KEYS = ("age_text", "proof_footer")
CHAT_KEYS = ("log_manual", "log_auto", "log_stars", "backup_channel", "proof_channel")
_PENDING = {}          # admin id -> (handler, message, state, data)


def masked(v):
    """Key: shuru aur aakhri ke kuch akshar, beech me stars."""
    n = 4 if len(v) >= 14 else (2 if len(v) >= 8 else 0)
    return v[:n] + "*" * 8 + v[-n:] if n else "*" * 8


def _code(v, limit=800):
    v = str(v)
    return f"<code>{esc(v[:limit])}{'…' if len(v) > limit else ''}</code>"


async def _chat_name(cid):
    try:
        return f"{esc((await bot.get_chat(int(cid))).title or '')} {_code(cid)}"
    except Exception:
        return _code(cid)


async def current_value(key=None, pid=None, field=None):
    if key:
        v = str(get_s(key) or "")
        if key == "age_text":
            v = v or AGE_TEXT
        if key == "age_btn":
            v = v or AGE_BTN
        if not v:
            return "❌ set nahi hai"
        if key in SECRET_KEYS:
            return _code(masked(v))
        if key in ("manual_qr", "manual_qr2"):
            return "🖼 qr image set hai"
        if key in CHAT_KEYS:
            return "\n".join([await _chat_name(x) for x in v.split(",") if x.strip()])
        if key in HTML_KEYS:
            return v if len(v) <= 1500 else _code(re.sub(r"<[^>]+>", "", v))
        return _code(v)
    p = prod(pid)
    v = p["group_id" if field == "group" else field]
    if field == "group_btns":
        try:
            btns = json.loads(v or "[]")
        except Exception:
            btns = []
        return "\n".join(f"• {_code(f'{a} | {b}', 120)}" for a, b in btns) or "❌ koi button nahi"
    if field == "group":
        return await _chat_name(p["group_id"]) if p["group_id"] else "❌ set nahi hai"
    if v in (None, "", 0):
        return "❌ set nahi hai"
    if field in ("price", "mrp"):
        return _code(inr(v))
    return _code(v)


async def now_block(key=None, pid=None, field=None):
    return f"📌 <b>currently set:</b>\n{await current_value(key, pid, field)}"


async def new_value(m: Message, key, field):
    if m.photo:
        return "🖼 nayi image"
    if m.chat_shared:
        return await _chat_name(m.chat_shared.chat_id)
    fo = m.forward_origin
    if fo is not None and (key in CHAT_KEYS or field == "group"):
        chat = getattr(fo, "chat", None) or getattr(fo, "sender_chat", None)
        if chat:
            return f"{esc(chat.title or '')} {_code(chat.id)}"
    v = (m.text or "").strip()
    if v == "0":
        return "0 (hata diya jayega)"
    if key in SECRET_KEYS:
        return _code(masked(v))
    if key in HTML_KEYS:
        return m.html_text.strip() if len(m.html_text) <= 1500 else _code(v)
    return _code(v)


async def confirm_edit(handler, m: Message, data):
    """Edit wale steps par seedha save mat karo - pehle confirm."""
    state = data["state"]
    func = data["handler"].callback
    edit_funcs = (got_setting, got_setting_photo, got_field, got_chat_shared, got_pg_desc, got_pg_btn)
    text = (m.text or "").strip()
    if (func not in edit_funcs or text == CANCEL_TXT or text.startswith("/")
            or not (text or m.photo or m.chat_shared or m.forward_origin)):
        return await handler(m, data)
    d = await state.get_data()
    st = await state.get_state()
    key = d.get("key") if st == AS.setting.state else None
    pid = d.get("pid")
    field = {AS.field.state: d.get("field"), AS.pg_desc.state: "group_desc",
             AS.pg_btn.state: "group_btns"}.get(st)
    if not key and not field:
        return await handler(m, data)
    cur = await current_value(key, pid, field)
    new = await new_value(m, key, field)
    name = key or field
    label = "➕ naya button add hoga" if field == "group_btns" else "🆕 naya"
    _PENDING[m.from_user.id] = (func, m, st, dict(d))
    if key in SECRET_KEYS:                       # key chat me padi na rahe
        try:
            await m.delete()
        except Exception:
            pass
    await show(m, f"✏️ <b>{name} update</b>\n\n📌 <b>currently:</b>\n{cur}\n\n{label}:\n{new}\n\n"
                  f"kya aap update karna chahte hain?",
               kb([B("✅ yes, update", "x_cfm", "success")], [B("❌ cancel / back", "x_cfm_no", "danger")]))


adm.message.middleware(confirm_edit)


@adm.callback_query(F.data == "x_cfm")
async def x_cfm(c: CallbackQuery, state: FSMContext):
    item = _PENDING.pop(c.from_user.id, None)
    if not item or await state.get_state() != item[2] or await state.get_data() != item[3]:
        return await c.answer("ye step expire ho gaya. dobara try karo.", show_alert=True)
    await c.answer()
    try:
        await c.message.delete()
    except Exception:
        pass
    await item[0](item[1], state)          # wahi purana save wala code (validation ke saath)


@adm.callback_query(F.data == "x_cfm_no")
async def x_cfm_no(c: CallbackQuery, state: FSMContext):
    item = _PENDING.pop(c.from_user.id, None)
    d = await state.get_data()
    await state.clear()
    if d.get("pid") is not None:
        cb = f"x_pv:{d['pid']}" if d.get("field") else f"x_pg:{d['pid']}"
        markup = kb([B("🔙 back", cb, "primary")])
    elif d.get("key"):
        markup = back_for(d["key"])
    else:
        markup = kb([B("🔙 admin menu", "x_menu", "primary")])
    await show(c, "👌 cancel kar diya, kuch nahi badla.", markup)
    if item and d.get("field") == "group":
        await c.message.answer(sc("👌"), reply_markup=main_kb(c.from_user.id))


# ----- admins (owner only): add / edit permissions / remove -----
async def admins_view(ev):
    rows = q("SELECT * FROM admins ORDER BY added")
    owners = ", ".join(f"<code>{o}</code>" for o in OWNER_IDS)
    btns = [[B(f"👮 {r['name']} • {r['id']}", f"x_adm_v:{r['id']}", "primary"),
             B("🗑 remove", f"x_adm_rm:{r['id']}", "danger")] for r in rows]
    btns.append([B("➕ add admin", "x_adm_add", "success")])
    btns.append([B("🔙 admin menu", "x_menu", "danger")])
    note = ("tap a name to edit permissions, tap 🗑 to remove." if rows else "no extra admins yet. tap ➕ to add one.")
    await show(ev, f"👮 <b>admins</b> (add / remove)\n\n🔒 owners: {owners}\n\n{note}", kb(*btns))


async def admin_detail(ev, aid):
    r = q("SELECT * FROM admins WHERE id=?", (aid,), one=True)
    if not r:
        return await admins_view(ev)
    perms = (r["perms"] or "").split(",")
    rows = [[B(("✅ " if k in perms else "❌ ") + label, f"x_adm_t:{aid}:{k}", "success" if k in perms else "danger")]
            for k, label in PERMS.items()]
    rows.append([B("🗑 remove admin", f"x_adm_rm:{aid}", "danger")])
    rows.append([B("🔙 back", "x_adm", "primary")])
    await show(ev, f"👮 <b>{esc(r['name'])}</b>  (<code>{aid}</code>)\n\ntap a permission to turn it on/off:", kb(*rows))


@adm.callback_query(F.data == "x_adm")
async def x_adm(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await admins_view(c)
    await c.answer()


@adm.callback_query(F.data.startswith("x_adm_v:"))
async def x_adm_v(c: CallbackQuery):
    await admin_detail(c, int(c.data.split(":")[1]))
    await c.answer()


@adm.callback_query(F.data.startswith("x_adm_t:"))
async def x_adm_t(c: CallbackQuery):
    _, aid, perm = c.data.split(":")
    aid = int(aid)
    r = q("SELECT perms FROM admins WHERE id=?", (aid,), one=True)
    if r and perm in PERMS:
        cur = [p for p in (r["perms"] or "").split(",") if p]
        cur = [p for p in cur if p != perm] if perm in cur else cur + [perm]
        ex("UPDATE admins SET perms=? WHERE id=?", (",".join(cur), aid))
    await admin_detail(c, aid)
    await c.answer()


@adm.callback_query(F.data.startswith("x_adm_rm:"))
async def x_adm_rm(c: CallbackQuery):
    aid = int(c.data.split(":")[1])
    r = q("SELECT name FROM admins WHERE id=?", (aid,), one=True)
    if not r:
        await admins_view(c)
        return await c.answer()
    await show(c, f"🗑 remove <b>{esc(r['name'])}</b> (<code>{aid}</code>) from admins?",
               kb([B("✅ yes, remove", f"x_adm_rmy:{aid}", "danger"), B("❌ no", "x_adm", "success")]))
    await c.answer()


@adm.callback_query(F.data.startswith("x_adm_rmy:"))
async def x_adm_rmy(c: CallbackQuery):
    aid = int(c.data.split(":")[1])
    if ex("DELETE FROM admins WHERE id=?", (aid,)).rowcount:
        await say(aid, "ℹ️ your admin access was removed.")
    await admins_view(c)
    await c.answer(sc("removed"))


@adm.callback_query(F.data == "x_adm_add")
async def x_adm_add(c: CallbackQuery, state: FSMContext):
    await state.set_state(AS.adm_add)
    await show(c, "➕ <b>add admin</b>\n\nsend the person's <b>Telegram user ID</b>, or forward any message from them.\n"
                  "(if forwarding is hidden by their privacy, use the ID)",
               kb([B("❌ cancel", "x_adm", "danger")]))
    await c.answer()


@adm.message(AS.adm_add)
async def got_admin(m: Message, state: FSMContext):
    uid, name = None, ""
    fo = m.forward_origin
    if fo is not None and getattr(fo, "type", "") == "user":
        uid, name = fo.sender_user.id, fo.sender_user.full_name
    elif m.text and m.text.strip().isdigit():
        uid = int(m.text.strip())
    if not uid:
        return await show(m, "❌ send a numeric user ID or forward a message from them:")
    if is_owner(uid) or q("SELECT 1 FROM admins WHERE id=?", (uid,), one=True):
        await state.clear()
        return await show(m, "ℹ️ already an admin.", kb([B("🔙 admins", "x_adm", "primary")]))
    if not name:
        u = q("SELECT name FROM users WHERE id=?", (uid,), one=True)
        name = u["name"] if u else str(uid)
    ex("INSERT INTO admins(id,name,perms,added) VALUES(?,?,?,?)", (uid, name, DEFAULT_PERMS, int(time.time())))
    await state.clear()
    await say(uid, "👮 you were added as an admin. send /start to see the 🛠 Admin Panel button.")
    await show(m, f"✅ <b>{esc(name)}</b> added as admin. set their permissions 👇",
               kb([B("✏️ edit permissions", f"x_adm_v:{uid}", "primary")], [B("🔙 admins", "x_adm", "danger")]))


# ----- broadcast -----
@adm.callback_query(F.data == "x_bc")
async def x_bc(c: CallbackQuery, state: FSMContext):
    await state.set_state(AS.bc)
    await show(c, "📢 send the message (text / photo / video) to broadcast to all users:",
               kb([B("❌ cancel", "x_cancel", "danger")]))
    await c.answer()


@adm.message(AS.bc)
async def do_bc(m: Message, state: FSMContext):
    await state.clear()
    ok = fail = 0
    for u in q("SELECT id FROM users"):
        try:
            await bot.copy_message(u["id"], m.chat.id, m.message_id)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await show(m, f"📢 done. sent: {ok}  failed: {fail}", BACK())


# ----- fallback: admin button pressed without permission -----
fb = Router()


@fb.callback_query(F.data.startswith("x_"))
async def no_perm(c: CallbackQuery):
    await c.answer(sc("⛔ you don't have permission"), show_alert=True)


@fb.callback_query()
async def dead_button(c: CallbackQuery):
    """Koi handler match nahi hua = purana / dead button -> message hata do."""
    try:
        await c.message.delete()
    except Exception:
        pass
    await c.answer(sc("this button has expired"), show_alert=True)


# ====================================================================
#                              BACKGROUND
# ====================================================================
async def feedback_once():
    """5 min tak vote nahi aaya -> admin ka 1st emoji CHUP-CHAAP add (user ko koi message / alert nahi)."""
    for r in q("SELECT * FROM feedback_pending WHERE done=0 AND due_at<=?", (int(time.time()),)):
        if not ex("UPDATE feedback_pending SET done=1 WHERE purchase_id=? AND done=0", (r["purchase_id"],)).rowcount:
            continue                                            # user ne abhi vote kar diya
        try:
            ex("INSERT OR IGNORE INTO prod_reacts(product_id,user_id,idx) VALUES(?,?,0)",
               (r["product_id"], r["user_id"]))                 # IGNORE: user ka apna reaction override na ho
        except sqlite3.Error as e:
            log.warning("auto react fail: %s", e)
        try:
            await bot.edit_message_reply_markup(chat_id=r["chat_id"], message_id=r["message_id"], reply_markup=None)
        except Exception:
            pass                                                # text edit / message nahi - sirf buttons gayab


async def feedback_loop():
    """DB based => restart-safe: bot band tha to bhi pending rows start hote hi process ho jati hain."""
    while True:
        try:
            await feedback_once()
        except Exception as e:
            log.warning("feedback loop error: %s", e)
        await asyncio.sleep(20)


async def janitor_once():
    now = time.time()
    for r in q("SELECT rowid AS rid, * FROM del_queue WHERE at<=?", (now,)):
        try:
            await bot.delete_message(r["chat_id"], r["message_id"])
        except Exception:
            pass
        ex("DELETE FROM del_queue WHERE rowid=?", (r["rid"],))
    for r in q("SELECT chat_id, message_id FROM ui_msgs WHERE exp<=?", (now,)):   # purane menu / button messages
        try:
            await bot.delete_message(r["chat_id"], r["message_id"])
        except Exception:
            pass
        ex("DELETE FROM ui_msgs WHERE chat_id=? AND message_id=?", (r["chat_id"], r["message_id"]))


async def janitor():
    """Deletes preview messages after their TTL (survives restarts)."""
    while True:
        await asyncio.sleep(20)
        try:
            await janitor_once()
        except Exception as e:
            log.warning("janitor error: %s", e)


async def cleanup_once():
    """Sirf dead cheezein hataata hai. Purchases / users / paid payments / reports safe rehte hain."""
    now = time.time()
    # 1) purane approved/rejected admin cards (jinme ab koi button nahi)
    for r in q("""SELECT c.chat_id, c.message_id FROM mp_cards c
                  LEFT JOIN manual_payments m ON m.id=c.mp_id
                  WHERE m.id IS NULL OR (m.status!='pending' AND m.ts<?)""",
               (now - CARD_KEEP_HOURS * 3600,)):
        try:
            await bot.delete_message(r["chat_id"], r["message_id"])
        except Exception:
            pass
        ex("DELETE FROM mp_cards WHERE chat_id=? AND message_id=?", (r["chat_id"], r["message_id"]))
    # 2) jin payments ka status pending nahi, unke QR pages
    for p in q("SELECT * FROM payments WHERE status!='pending' AND msg_id>0"):
        await drop_msg(p)
        ex("UPDATE payments SET msg_id=0 WHERE order_id=?", (p["order_id"],))
    # 3) purani expired / failed payment rows (paid rows reports ke liye rehti hain)
    ex("DELETE FROM payments WHERE status IN ('expired','cancelled','failed','renewed') AND expires<?",
       (now - 7 * 86400,))
    # 4) use ho chuke / expire invite links
    ex("DELETE FROM invites WHERE (used!=0 AND ts<?) OR ts<?", (now - 86400, now - INVITE_TTL - 3600))
    # 5) jin products ka ab koi wajood nahi unka bacha hua media / purani queue entries
    ex("DELETE FROM media WHERE product_id NOT IN (SELECT id FROM products)")
    ex("DELETE FROM del_queue WHERE at<?", (now - 3600,))          # janitor miss kar de to bhi safai
    # 6) memory me jama purana kachra (running kaam ko nahi chhuta)
    for k in [k for k, t in _pdn_last.items() if now - t > 3600]:
        _pdn_last.pop(k, None)
    for k in [k for k, t in _warned.items() if now - t > 7200]:
        _warned.pop(k, None)
    ex("DELETE FROM feedback_pending WHERE done=1 AND due_at<?", (now - 7 * 86400,))
    # 7) db ko halka + fast rakho
    try:
        db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        db.execute("PRAGMA optimize")
    except sqlite3.Error:
        pass


async def cleanup_loop():
    await asyncio.sleep(60)
    while True:
        try:
            await cleanup_once()
        except Exception as e:
            log.warning("cleanup error: %s", e)
        await asyncio.sleep(3600)


async def main():
    global bot
    init_db()
    try:
        cloud_load()
    except Exception as e:
        log.error("MongoDB connect FAIL: %s: %s", type(e).__name__, e)
        raise
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(user)
    dp.include_router(adm)
    dp.include_router(fb)
    for p in q("SELECT order_id FROM payments WHERE status='pending'"):   # resume pending payments
        start_watch(p["order_id"])
    asyncio.create_task(cloud_loop())
    asyncio.create_task(janitor())
    asyncio.create_task(feedback_loop())
    asyncio.create_task(auto_backup())
    asyncio.create_task(cleanup_loop())
    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="🚀 Start / open main menu"),
            BotCommand(command="product", description="📦 Products"),
            BotCommand(command="refer", description="🎁 Refer & Earn")])
        for oid in OWNER_IDS:                        # ye command sirf owner ko menu me dikhegi
            try:
                await bot.set_my_commands([
                    BotCommand(command="start", description="🚀 Start / open main menu"),
                    BotCommand(command="product", description="📦 Products"),
                    BotCommand(command="refer", description="🎁 Refer & Earn"),
                    BotCommand(command="send_product_link", description="🔗 Send private channel link")],
                    scope=BotCommandScopeChat(chat_id=oid))
            except Exception as e:
                log.warning("owner commands fail %s: %s", oid, e)
    except Exception as e:
        log.warning("set_my_commands fail: %s", e)
    await bot.delete_webhook(drop_pending_updates=True)
    log.info("bot started")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await cloud_save()                      # band hone se pehle aakhri save
        if _http is not None and not _http.closed:
            await _http.close()


if __name__ == "__main__":
    asyncio.run(main())
