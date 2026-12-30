
"""QUIZ BDG PLAY STAR ROBOT - single file bot.
Install:  pip install -r requirements.txt
Run:      python bot.py
"""
import asyncio, html, io, json, os, random, secrets, time
from datetime import date, time as dtime

import aiohttp
from dotenv import load_dotenv
from telegram import (BotCommand, InlineKeyboardButton as B,
                      InlineKeyboardMarkup as M, Poll, Update)
from telegram.constants import ParseMode
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, PollAnswerHandler, filters)

load_dotenv()

# ================= CONFIG =================
BOT_NAME = "QUIZ BDG PLAY STAR"
TOKEN = os.environ["BOT_TOKEN"]
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
SECONDS = int(os.getenv("QUESTION_SECONDS", "30"))
REF_STARS = int(os.getenv("REFERRAL_STARS", "5"))
UPI_ID = os.getenv("UPI_ID", "")
UPI_QR = os.getenv("UPI_QR_FILE_ID", "")
DAILY_CHAT = os.getenv("DAILY_CHAT_ID", "")
DAILY_TOPIC = os.getenv("DAILY_TOPIC", "General Knowledge")
DB_FILE = os.getenv("DB_FILE", "data.json")
MONGO_URI = os.getenv("MONGODB_URI", "")
PERMS = ["users", "stars", "ban", "broadcast", "orders", "stats"]
LEVELS = [(0, "🌱 Rookie"), (50, "⭐ Learner"), (200, "🔥 Pro"), (500, "💎 Master"), (1000, "👑 Legend")]
MEDALS = ["🥇", "🥈", "🥉"]
FRAMES = ["✨", "🌙✨", "⭐🌙✨", "🌈⭐🌙✨", "🌠🌈⭐🌙✨"]

# ================= STORAGE =================
# With MONGODB_URI set the data lives in MongoDB (safe on Heroku).
# Without it, a local data.json file is used (good for Termux).
COLLECTIONS = ["users", "quizzes", "results", "books", "orders"]
db = {k: {} for k in COLLECTIONS}
_mongo = None

if MONGO_URI:
    from pymongo import MongoClient
    _mongo = MongoClient(MONGO_URI, serverSelectionTimeoutMS=8000)["quizbot"]["store"]
    for _doc in _mongo.find():
        if _doc["_id"] in db:
            db[_doc["_id"]] = _doc.get("data", {})
elif os.path.exists(DB_FILE):
    with open(DB_FILE, encoding="utf-8") as f:
        db.update(json.load(f))

def save():
    if _mongo is not None:
        for k in COLLECTIONS:
            _mongo.replace_one({"_id": k}, {"_id": k, "data": db[k]}, upsert=True)
        return
    tmp = DB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False)
    os.replace(tmp, DB_FILE)

def user(uid, name=""):
    u = db["users"].setdefault(str(uid), {
        "name": name, "stars": 0, "referred_by": None, "referrals": 0, "promo": "",
        "html": False, "banned": False, "admin": False, "perms": [],
        "streak": 0, "last_day": "", "channels": [], "contacts": []})
    if name:
        u["name"] = name
    return u

def level(n):
    out = LEVELS[0][1]
    for need, title in LEVELS:
        if n >= need:
            out = title
    return out

def medal(i):
    return MEDALS[i] if i < 3 else f"{i + 1}."

def add_stars(uid, n):
    u = user(uid)
    u["stars"] = max(0, u["stars"] + n)
    return u["stars"]

def is_owner(uid):
    return uid == OWNER_ID

def can(uid, perm):
    u = user(uid)
    return is_owner(uid) or (u["admin"] and perm in u["perms"])

def is_admin(uid):
    return is_owner(uid) or user(uid)["admin"]

def top_stars(n=10):
    rows = sorted(db["users"].items(), key=lambda kv: -kv[1]["stars"])[:n]
    lines = ["🌟 *Top Stars*", ""]
    lines += [f"{medal(i)} {u['name'] or uid} — {u['stars']}⭐ {level(u['stars'])}"
              for i, (uid, u) in enumerate(rows)]
    return "\n".join(lines)

def top_refs(n=10):
    rows = sorted(db["users"].items(), key=lambda kv: -kv[1]["referrals"])[:n]
    lines = ["🎁 *Top Referrers*", ""]
    lines += [f"{medal(i)} {u['name'] or uid} — {u['referrals']} friends"
              for i, (uid, u) in enumerate(rows)]
    return "\n".join(lines)

# ================= KEYBOARDS =================
def menu_kb(uid):
    rows = [
        [B("📝 Create Quiz", callback_data="m:create"), B("🤖 AI Quiz", callback_data="m:ai")],
        [B("📚 My Quizzes", callback_data="m:mine"), B("🏆 Top Stars", callback_data="m:top")],
        [B("🛍 E-Book Shop", callback_data="m:shop"), B("🎁 Refer & Earn", callback_data="m:refer")],
        [B("📢 Channels", callback_data="m:channels"), B("👥 Contacts", callback_data="m:contacts")],
        [B("👤 Profile", callback_data="m:profile"), B("⚙️ Settings", callback_data="m:settings")],
    ]
    if is_admin(uid):
        rows.append([B("👑 Admin Panel", callback_data="a:home")])
    return M(rows)

def back(to="m:home"):
    return M([[B("⬅️ Back", callback_data=to)]])

# ================= AI =================
async def ai_questions(topic, n=10, lang="Hindi"):
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set")
    prompt = (f"Create {n} multiple choice questions on: {topic}. Language: {lang}. "
              "Return only a JSON list. Each item: q (max 250 chars), o (list of 4 options, "
              "max 90 chars each), a (index 0-3 of the correct option), e (short explanation, max 150 chars). "
              "Original, factual, exactly one correct answer.")
    url = f"https://generativelanguage.googleapis.com/v1alpha/models/{GEMINI_MODEL}:generateContent?key={GEMINI_KEY}"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=body, timeout=aiohttp.ClientTimeout(total=60)) as r:
            r.raise_for_status()
            data = await r.json()
    raw = data["candidates"][0]["content"]["parts"][0]["text"]
    out = []
    for it in json.loads(raw):
        opts = [str(o)[:100] for o in it["o"]][:4]
        if len(opts) == 4 and it["a"] in range(4):
            out.append({"q": str(it["q"])[:300], "o": opts, "a": int(it["a"]),
                        "e": str(it.get("e", ""))[:200]})
    return out

# ================= MENU =================
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    me = update.effective_user
    new = str(me.id) not in db["users"]
    u = user(me.id, me.full_name)
    if u["banned"]:
        return await update.message.reply_text("You are banned.")
    if ctx.args and ctx.args[0].startswith("ref_") and new:
        ref = ctx.args[0][4:]
        if ref.isdigit() and ref != str(me.id) and ref in db["users"]:
            u["referred_by"] = int(ref)
            db["users"][ref]["referrals"] += 1
            add_stars(int(ref), REF_STARS)
            try:
                await ctx.bot.send_message(int(ref), f"🎉 A friend joined with your link! +{REF_STARS}⭐")
            except Exception:
                pass
    elif ctx.args and not ctx.args[0].startswith("ref_"):
        save()
        return await play(update, ctx, ctx.args[0])
    save()
    msg = await update.message.reply_text("✨")
    for f in FRAMES:
        await asyncio.sleep(0.3)
        try:
            await msg.edit_text(f)
        except Exception:
            pass
    await msg.edit_text(
        f"✨ *Welcome to {BOT_NAME}* ✨\n\n🌙 Create quizzes, 🤖 make AI questions, "
        "🏆 win stars, 🛍 buy e-books.\n\nTap a button to begin 👇",
        parse_mode=ParseMode.MARKDOWN, reply_markup=menu_kb(me.id))

async def help_cmd(update, ctx):
    await update.message.reply_text(
        "/start - menu\n/create - make a quiz\n/ai topic - AI quiz\n/done - finish quiz\n"
        "/stop - stop running quiz\n/top - top stars\n/refer - referral link\n"
        "/setpromo text - promo under results\n/html - HTML report on/off\n/admin - admin panel")

async def on_menu(update, ctx):
    q = update.callback_query
    me = q.from_user
    u = user(me.id, me.full_name)
    if u["banned"]:
        return await q.answer("Banned", show_alert=True)
    await q.answer("✨")
    act = q.data.split(":", 1)[1]
    markup, text = back(), ""
    if act == "home":
        text, markup = f"✨ *{BOT_NAME}* ✨\nChoose 👇", menu_kb(me.id)
    elif act == "profile":
        text = (f"👤 *{me.full_name}*\n\n⭐ Stars: {u['stars']}\n🏅 Level: {level(u['stars'])}\n"
                f"🎁 Referrals: {u['referrals']}\n🔥 Streak: {u['streak']} days")
    elif act == "refer":
        link = f"https://t.me/{ctx.bot.username}?start=ref_{me.id}"
        text = f"🎁 *Refer & Earn*\nEach new student gives you {REF_STARS}⭐\n\n{link}\n\n" + top_refs()
    elif act == "top":
        text = top_stars()
    elif act == "settings":
        text = (f"⚙️ Promo: {u['promo'] or '-'}\nHTML report: {'on' if u['html'] else 'off'}\n\n"
                "/setpromo text\n/html")
    elif act == "create":
        text = "Send /create to start a new quiz."
    elif act == "ai":
        text = "Send: /ai topic\nExample: /ai Indian Polity"
    elif act == "mine":
        mine = [f"`{k}` {v['title']}" for k, v in db["quizzes"].items() if v["owner"] == me.id]
        text = "📚 *My Quizzes*\n\n" + ("\n".join(mine) if mine else "None yet. Use /create")
    elif act == "channels":
        text = ("📢 *Your channels / groups*\n\n" + ("\n".join(u["channels"]) or "None")
                + "\n\nAdd: /addchannel link\nRemove all: /clearchannels")
    elif act == "contacts":
        text = ("👥 *Your contacts*\n\n" + ("\n".join(u["contacts"]) or "None")
                + "\n\nAdd: /addcontact name number-or-username\nRemove all: /clearcontacts")
    elif act == "shop":
        return await shop(update, ctx)
    await q.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=markup,
                              disable_web_page_preview=True)

async def top_cmd(update, ctx):
    await update.message.reply_text(top_stars(), parse_mode=ParseMode.MARKDOWN)

async def refer_cmd(update, ctx):
    await update.message.reply_text(
        f"🎁 Your link:\nhttps://t.me/{ctx.bot.username}?start=ref_{update.effective_user.id}")

async def setpromo(update, ctx):
    user(update.effective_user.id)["promo"] = " ".join(ctx.args)[:500]
    save()
    await update.message.reply_text("✔️ Promo saved.")

async def html_toggle(update, ctx):
    u = user(update.effective_user.id)
    u["html"] = not u["html"]
    save()
    await update.message.reply_text("HTML report: " + ("on" if u["html"] else "off"))

async def add_item(update, ctx, key, label):
    text = " ".join(ctx.args)[:200]
    if not text:
        return await update.message.reply_text(f"Usage: /add{label} <text>")
    u = user(update.effective_user.id)
    if len(u[key]) >= 30:
        return await update.message.reply_text("Limit reached (30).")
    u[key].append(text)
    save()
    await update.message.reply_text("✔️ Added.")

async def addchannel(update, ctx):
    await add_item(update, ctx, "channels", "channel")

async def addcontact(update, ctx):
    await add_item(update, ctx, "contacts", "contact")

async def clearchannels(update, ctx):
    user(update.effective_user.id)["channels"] = []
    save()
    await update.message.reply_text("Cleared.")

async def clearcontacts(update, ctx):
    user(update.effective_user.id)["contacts"] = []
    save()
    await update.message.reply_text("Cleared.")

# ================= CREATE QUIZ =================
async def create(update, ctx):
    if update.effective_chat.type != "private":
        return await update.message.reply_text("Create quizzes in private chat.")
    ctx.user_data["draft"] = {"title": None, "questions": []}
    await update.message.reply_text("📝 Send the quiz name.")

async def ai_cmd(update, ctx):
    topic = " ".join(ctx.args).strip()
    if not topic:
        return await update.message.reply_text("Usage: /ai topic\nExample: /ai Indian Polity")
    wait = await update.message.reply_text("🤖 Making questions...")
    try:
        qs = await ai_questions(topic, 10)
    except Exception as e:
        return await wait.edit_text(f"AI error: {str(e)[:150]}")
    if not qs:
        return await wait.edit_text("Could not make questions. Try another topic.")
    qid = secrets.token_hex(4)
    db["quizzes"][qid] = {"title": f"AI: {topic}"[:100], "questions": qs,
                          "owner": update.effective_user.id}
    save()
    await wait.edit_text(f"✅ Ready! {len(qs)} questions.\nhttps://t.me/{ctx.bot.username}?start={qid}\n"
                         f"Group: /play {qid}")

async def on_text(update, ctx):
    me = update.effective_user
    if ctx.user_data.get("await") and await handle_flow(update, ctx):
        return
    d = ctx.user_data.get("draft")
    if d is None:
        return
    text = update.message.text.strip()
    if not d["title"]:
        d["title"] = text[:100]
        return await update.message.reply_text(
            "Now send a Quiz poll, or write:\n\nCapital of India?\nMumbai\nNew Delhi ✅\nKolkata\n\n/done to finish")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    opts = lines[1:]
    right = [i for i, o in enumerate(opts) if "✅" in o]
    opts = [o.replace("✅", "").strip() for o in opts]
    if (len(lines) < 3 or not 2 <= len(opts) <= 10 or len(right) != 1 or len(lines[0]) > 300
            or any(not 1 <= len(o) <= 100 for o in opts)):
        return await update.message.reply_text("Wrong format: question, 2-10 options, exactly one ✅")
    d["questions"].append({"q": lines[0], "o": opts, "a": right[0], "e": ""})
    await update.message.reply_text(f"✔️ Question {len(d['questions'])} added.")

async def on_poll(update, ctx):
    d = ctx.user_data.get("draft")
    p = update.message.poll
    if not d or not d["title"]:
        return await update.message.reply_text("Use /create first.")
    if p.type != Poll.QUIZ or p.correct_option_id is None:
        return await update.message.reply_text("I cannot see the answer. Send text with ✅ instead.")
    d["questions"].append({"q": p.question, "o": [o.text for o in p.options],
                           "a": p.correct_option_id, "e": ""})
    await update.message.reply_text(f"✔️ Question {len(d['questions'])} added.")

async def done(update, ctx):
    d = ctx.user_data.get("draft")
    if not d or not d["questions"]:
        return await update.message.reply_text("Add at least one question first.")
    qid = secrets.token_hex(4)
    db["quizzes"][qid] = {**d, "owner": update.effective_user.id}
    save()
    ctx.user_data.pop("draft", None)
    await update.message.reply_text(
        f"✅ Quiz ready! ID: {qid}\nhttps://t.me/{ctx.bot.username}?start={qid}\nGroup: /play {qid}")

async def cancel(update, ctx):
    ctx.user_data.clear()
    await update.message.reply_text("Cancelled.")

# ================= PLAY =================
async def play_cmd(update, ctx):
    if not ctx.args:
        return await update.message.reply_text("Usage: /play QUIZ_ID")
    await play(update, ctx, ctx.args[0])

async def play(update, ctx, qid):
    chat = update.effective_chat.id
    q = db["quizzes"].get(qid)
    if not q:
        return await update.effective_message.reply_text("Quiz not found.")
    if "run" in ctx.chat_data:
        return await update.effective_message.reply_text("A quiz is already running. /stop first.")
    run = {"qid": qid, "i": 0, "score": {}, "poll": None}
    ctx.chat_data["run"] = run
    await update.effective_message.reply_text(
        f"🎯 *{q['title']}*\n{len(q['questions'])} questions, {SECONDS}s each. Get ready!",
        parse_mode=ParseMode.MARKDOWN)
    await asyncio.sleep(2)
    await ask(ctx, chat, run)

async def ask(ctx, chat, run):
    qs = db["quizzes"][run["qid"]]["questions"]
    if run["i"] >= len(qs):
        return await finish(ctx, chat, run)
    it = qs[run["i"]]
    kwargs = {"explanation": it["e"][:200]} if it.get("e") else {}
    msg = await ctx.bot.send_poll(chat, f"Q{run['i'] + 1}. {it['q']}"[:300], it["o"], type=Poll.QUIZ,
                                  correct_option_id=it["a"], is_anonymous=False,
                                  open_period=SECONDS, **kwargs)
    run["poll"] = msg.poll.id
    ctx.bot_data[msg.poll.id] = (run, it["a"], time.time())
    ctx.job_queue.run_once(next_q, SECONDS + 2, chat_id=chat, data={"run": run}, name=str(chat))

async def next_q(ctx):
    run = ctx.job.data["run"]
    chat = ctx.job.chat_id
    live = ctx.application.chat_data.get(chat, {})
    if live.get("run") is not run:
        return
    ctx.bot_data.pop(run["poll"], None)
    run["i"] += 1
    await ask(ctx, chat, run)

async def on_answer(update, ctx):
    a = update.poll_answer
    info = ctx.bot_data.get(a.poll_id)
    if not info or not a.user or not a.option_ids:
        return
    run, right, sent = info
    s = run["score"].setdefault(str(a.user.id), {"name": a.user.full_name, "ok": 0, "bad": 0, "t": 0.0})
    ok = a.option_ids[0] == right
    s["ok" if ok else "bad"] += 1
    s["t"] += time.time() - sent
    if ok:
        add_stars(a.user.id, 1)

async def finish(ctx, chat, run):
    ctx.application.chat_data.get(chat, {}).pop("run", None)
    quiz = db["quizzes"][run["qid"]]
    total = len(quiz["questions"])
    rows = sorted(run["score"].items(), key=lambda kv: (-kv[1]["ok"], kv[1]["t"]))
    lines = [f"🏆 *{quiz['title']}* — Result", ""]
    for i, (uid, s) in enumerate(rows[:30]):
        pct = round(100 * s["ok"] / total)
        lines.append(f"{medal(i)} {s['name']} | ✅{s['ok']} ❌{s['bad']} | {pct}% | ⏱{s['t']:.0f}s")
    if rows:
        add_stars(int(rows[0][0]), 5)
        lines += ["", f"🎉 Winner {rows[0][1]['name']} gets +5⭐"]
    else:
        lines.append("Nobody answered.")
    promo = user(quiz["owner"])["promo"]
    if promo:
        lines += ["", promo]
    text = "\n".join(lines)
    db["results"][str(chat)] = text
    save()
    try:
        await ctx.bot.send_message(chat, text[:4096], parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await ctx.bot.send_message(chat, text[:4096])
    if user(quiz["owner"])["html"]:
        page = "<meta charset='utf-8'><pre>" + html.escape(text) + "</pre>"
        await ctx.bot.send_document(chat, io.BytesIO(page.encode()), filename="result.html")

async def stop(update, ctx):
    run = ctx.chat_data.get("run")
    if not run:
        return await update.message.reply_text("No quiz is running.")
    chat = update.effective_chat
    if chat.type != "private":
        m = await chat.get_member(update.effective_user.id)
        if m.status not in ("administrator", "creator") and not is_admin(update.effective_user.id):
            return await update.message.reply_text("Only admins can stop it.")
    for j in ctx.job_queue.get_jobs_by_name(str(chat.id)):
        j.schedule_removal()
    await finish(ctx, chat.id, run)

async def result(update, ctx):
    await update.message.reply_text(db["results"].get(str(update.effective_chat.id), "No result yet.")[:4096])

async def daily(ctx):
    """Daily AI quiz posted to DAILY_CHAT_ID."""
    if not DAILY_CHAT:
        return
    try:
        qs = await ai_questions(DAILY_TOPIC, 5)
    except Exception:
        return
    if not qs:
        return
    qid = "d" + secrets.token_hex(3)
    db["quizzes"][qid] = {"title": f"Daily: {DAILY_TOPIC}", "questions": qs, "owner": OWNER_ID}
    save()
    chat = int(DAILY_CHAT)
    ctx.application.chat_data[chat]  # creates the dict if missing
    await ctx.bot.send_message(chat, f"🌅 *Daily Quiz*\nTopic: {DAILY_TOPIC}\nStarting in 10 seconds!",
                               parse_mode=ParseMode.MARKDOWN)
    await asyncio.sleep(10)
    run = {"qid": qid, "i": 0, "score": {}, "poll": None}
    ctx.application.chat_data[chat]["run"] = run
    await ask(ctx, chat, run)

async def streak(update, ctx):
    u = user(update.effective_user.id)
    today = str(date.today())
    if u["last_day"] == today:
        return await update.message.reply_text(f"🔥 Streak: {u['streak']} days. Come back tomorrow!")
    yesterday = str(date.fromordinal(date.today().toordinal() - 1))
    u["streak"] = u["streak"] + 1 if u["last_day"] == yesterday else 1
    u["last_day"] = today
    bonus = 10 if u["streak"] % 7 == 0 else 1
    add_stars(update.effective_user.id, bonus)
    save()
    await update.message.reply_text(f"🔥 Day {u['streak']}! +{bonus}⭐")

# ================= SHOP (manual UPI) =================
async def shop(update, ctx):
    q = update.callback_query
    books = db["books"]
    rows = [[B(f"📖 {b['title']} — ₹{b['price']}", callback_data=f"s:{k}")] for k, b in books.items()]
    rows.append([B("⬅️ Back", callback_data="m:home")])
    text = "🛍 *E-Book Shop*\n\n" + ("Choose a book 👇" if books else "No books yet.")
    if q:
        await q.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=M(rows))
    else:
        await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=M(rows))

async def on_shop(update, ctx):
    q = update.callback_query
    await q.answer()
    bid = q.data.split(":", 1)[1]
    b = db["books"].get(bid)
    if not b:
        return await q.edit_message_text("Book not found.", reply_markup=back("m:shop"))
    ctx.user_data["await"] = ("pay", bid)
    text = (f"📖 *{b['title']}*\nPrice: ₹{b['price']}\n\nPay by UPI to: `{UPI_ID or 'not set'}`\n"
            "Then send the payment *screenshot* here, and write the UTR number in the caption.")
    await q.edit_message_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=back("m:shop"))
    if UPI_QR:
        await ctx.bot.send_photo(q.message.chat_id, UPI_QR, caption="Scan to pay")

async def on_photo(update, ctx):
    aw = ctx.user_data.get("await")
    if not aw or aw[0] != "pay":
        return
    bid = aw[1]
    b = db["books"].get(bid)
    if not b:
        return
    me = update.effective_user
    oid = secrets.token_hex(3)
    db["orders"][oid] = {"user": me.id, "name": me.full_name, "book": bid,
                         "utr": (update.message.caption or "")[:50], "status": "pending"}
    save()
    ctx.user_data.pop("await", None)
    await update.message.reply_text(f"✅ Order {oid} received. Wait for approval.")
    kb = M([[B("✅ Approve", callback_data=f"o:ok:{oid}"), B("❌ Reject", callback_data=f"o:no:{oid}")]])
    for uid, u in list(db["users"].items()):
        if int(uid) == OWNER_ID or (u["admin"] and "orders" in u["perms"]):
            try:
                await ctx.bot.send_photo(int(uid), update.message.photo[-1].file_id,
                                         caption=f"🧾 Order {oid}\n{me.full_name}\n{b['title']} ₹{b['price']}\nUTR: {db['orders'][oid]['utr'] or '-'}",
                                         reply_markup=kb)
            except Exception:
                pass

async def on_order(update, ctx):
    q = update.callback_query
    if not can(q.from_user.id, "orders"):
        return await q.answer("No permission", show_alert=True)
    _, act, oid = q.data.split(":")
    o = db["orders"].get(oid)
    if not o or o["status"] != "pending":
        return await q.answer("Already handled", show_alert=True)
    o["status"] = "approved" if act == "ok" else "rejected"
    save()
    await q.answer("Done")
    await q.edit_message_caption((q.message.caption or "") + f"\n\n➡️ {o['status'].upper()}")
    if act == "ok":
        b = db["books"][o["book"]]
        await ctx.bot.send_document(o["user"], b["file_id"], caption=f"📖 {b['title']} — thank you!")
    else:
        await ctx.bot.send_message(o["user"], f"❌ Order {oid} was rejected. Contact admin.")

# ================= ADMIN =================
def admin_kb(uid):
    rows = []
    for key, label in [("users", "👥 Users"), ("stars", "⭐ Stars"), ("ban", "🚫 Ban/Unban"),
                       ("broadcast", "📣 Broadcast"), ("orders", "🧾 Orders"), ("stats", "📈 Stats")]:
        if can(uid, key):
            rows.append([B(label, callback_data=f"a:{key}")])
    if is_owner(uid):
        rows.append([B("🛡 Sub-admins", callback_data="a:admins"), B("📖 Books", callback_data="a:books")])
    rows.append([B("⬅️ Back", callback_data="m:home")])
    return M(rows)

async def admin_cmd(update, ctx):
    if not is_admin(update.effective_user.id):
        return
    await update.message.reply_text("👑 *Admin Panel*", parse_mode=ParseMode.MARKDOWN,
                                    reply_markup=admin_kb(update.effective_user.id))

async def on_admin(update, ctx):
    q = update.callback_query
    uid = q.from_user.id
    if not is_admin(uid):
        return await q.answer("No permission", show_alert=True)
    act = q.data.split(":", 1)[1]
    await q.answer()
    ab = back("a:home")
    if act == "home":
        return await q.edit_message_text("👑 *Admin Panel*", parse_mode=ParseMode.MARKDOWN, reply_markup=admin_kb(uid))
    if act in PERMS and not can(uid, act):
        return await q.answer("No permission", show_alert=True)
    if act == "users":
        rows = sorted(db["users"].items(), key=lambda kv: -kv[1]["stars"])[:25]
        text = f"👥 Users: {len(db['users'])}\n\n" + "\n".join(
            f"{uid} | {u['name'][:20]} | {u['stars']}⭐{' 🚫' if u['banned'] else ''}" for uid, u in rows)
    elif act == "stars":
        text = "⭐ /stars USER_ID +10  or  /stars USER_ID -5"
    elif act == "ban":
        text = "🚫 /ban USER_ID  or  /unban USER_ID"
    elif act == "broadcast":
        text = "📣 /cast your message"
    elif act == "orders":
        pend = [f"{k} | {o['name']} | {db['books'].get(o['book'], {}).get('title', '?')} | {o['status']}"
                for k, o in list(db["orders"].items())[-20:]]
        text = "🧾 Orders\n\n" + ("\n".join(pend) or "None")
    elif act == "stats":
        sold = sum(1 for o in db["orders"].values() if o["status"] == "approved")
        money = sum(int(db["books"].get(o["book"], {}).get("price", 0))
                    for o in db["orders"].values() if o["status"] == "approved")
        text = (f"📈 Users: {len(db['users'])}\nQuizzes: {len(db['quizzes'])}\n"
                f"Books sold: {sold}\nSales: ₹{money}")
    elif act == "admins" and is_owner(uid):
        subs = [f"{k} | {u['name'][:20]} | {','.join(u['perms']) or 'no powers'}"
                for k, u in db["users"].items() if u["admin"]]
        text = ("🛡 Sub-admins\n\n" + ("\n".join(subs) or "None") +
                "\n\n/addadmin USER_ID\n/rmadmin USER_ID\n/perm USER_ID " + "|".join(PERMS) + " (toggle)")
    elif act == "books" and is_owner(uid):
        text = ("📖 Books\n\n" + ("\n".join(f"{k} | {b['title']} | ₹{b['price']}" for k, b in db["books"].items()) or "None")
                + "\n\nAdd: send the PDF file with caption  Title | price\nRemove: /rmbook ID")
    else:
        return
    await q.edit_message_text(text[:4000], reply_markup=ab)

def target(ctx):
    return ctx.args[0] if ctx.args and ctx.args[0].isdigit() and ctx.args[0] in db["users"] else None

async def stars_cmd(update, ctx):
    if not can(update.effective_user.id, "stars"):
        return
    t = target(ctx)
    try:
        n = int(ctx.args[1])
    except Exception:
        n = None
    if not t or n is None:
        return await update.message.reply_text("Usage: /stars USER_ID +10")
    total = add_stars(int(t), n)
    save()
    await update.message.reply_text(f"✔️ Now {total}⭐")

async def ban_cmd(update, ctx, flag=True):
    if not can(update.effective_user.id, "ban"):
        return
    t = target(ctx)
    if not t or int(t) == OWNER_ID:
        return await update.message.reply_text("Usage: /ban USER_ID")
    db["users"][t]["banned"] = flag
    save()
    await update.message.reply_text("✔️ Done.")

async def unban_cmd(update, ctx):
    await ban_cmd(update, ctx, False)

async def cast(update, ctx):
    if not can(update.effective_user.id, "broadcast"):
        return
    text = " ".join(ctx.args)
    if not text:
        return await update.message.reply_text("Usage: /cast message")
    ok = 0
    for uid in list(db["users"]):
        try:
            await ctx.bot.send_message(int(uid), text)
            ok += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await update.message.reply_text(f"Sent to {ok} users.")

async def addadmin(update, ctx):
    if not is_owner(update.effective_user.id):
        return
    t = target(ctx)
    if not t:
        return await update.message.reply_text("Usage: /addadmin USER_ID (user must have started the bot)")
    db["users"][t]["admin"] = True
    db["users"][t]["perms"] = []
    save()
    await update.message.reply_text("✔️ Admin added with no powers. Use /perm to give powers.")

async def rmadmin(update, ctx):
    if not is_owner(update.effective_user.id):
        return
    t = target(ctx)
    if not t:
        return await update.message.reply_text("Usage: /rmadmin USER_ID")
    db["users"][t]["admin"] = False
    db["users"][t]["perms"] = []
    save()
    await update.message.reply_text("✔️ Removed.")

async def perm(update, ctx):
    if not is_owner(update.effective_user.id):
        return
    t = target(ctx)
    if not t or len(ctx.args) < 2 or ctx.args[1] not in PERMS:
        return await update.message.reply_text("Usage: /perm USER_ID " + "|".join(PERMS))
    p = db["users"][t]["perms"]
    if ctx.args[1] in p:
        p.remove(ctx.args[1])
    else:
        p.append(ctx.args[1])
    save()
    await update.message.reply_text("Powers now: " + (", ".join(p) or "none"))

async def on_book(update, ctx):
    if not is_owner(update.effective_user.id):
        return
    cap = update.message.caption or ""
    if "|" not in cap:
        return await update.message.reply_text("Caption format:  Title | price")
    title, price = [x.strip() for x in cap.split("|", 1)]
    if not price.isdigit():
        return await update.message.reply_text("Price must be a number.")
    bid = secrets.token_hex(2)
    db["books"][bid] = {"title": title[:60], "price": int(price), "file_id": update.message.document.file_id}
    save()
    await update.message.reply_text(f"✔️ Book added: {bid}")

async def rmbook(update, ctx):
    if is_owner(update.effective_user.id) and ctx.args and ctx.args[0] in db["books"]:
        db["books"].pop(ctx.args[0])
        save()
        await update.message.reply_text("✔️ Removed.")

async def handle_flow(update, ctx):

async def ai_toggle(update, context):
    user_id = str(update.effective_user.id)
     user = db["users"].setdefault(user_id, {})
    current_status = user.get("ai_enabled", True)
    new_status = not current_status
    user["ai_enabled"] = new_status
    save()
    status_text = "on" if new_status else "off"
    await update.message.reply_text(f"एआई सुविधा अब {status_text} है।")

return False

# ================= MAIN =================
COMMANDS = [
    ("start", "✨ Main menu", start), ("help", "🆘 Help", help_cmd),
    ("create", "📝 Create quiz", create), ("ai", "🤖 AI quiz: /ai topic", ai_cmd),
    ("done", "✅ Finish quiz", done), ("cancel", "Cancel", cancel),
    ("play", "▶️ Play quiz in group", play_cmd), ("stop", "⏹ Stop quiz", stop),
    ("result", "🏆 Last result", result), ("top", "🌟 Top stars", top_cmd),
    ("refer", "🎁 Refer & earn", refer_cmd), ("streak", "🔥 Daily streak", streak),
    ("setpromo", "📣 Set promo", setpromo), ("html", "📑 HTML report", html_toggle),
    ("addchannel", "📢 Add channel", addchannel), ("clearchannels", "Clear channels", clearchannels),
    ("addcontact", "👥 Add contact", addcontact), ("clearcontacts", "Clear contacts", clearcontacts),
    ("admin", "👑 Admin panel", admin_cmd), ("stars", "Manage stars", stars_cmd),
    ("ban", "Ban user", ban_cmd), ("unban", "Unban user", unban_cmd), ("cast", "Broadcast", cast),
    ("addadmin", "Add sub-admin", addadmin), ("rmadmin", "Remove sub-admin", rmadmin),
    ("perm", "Toggle admin power", perm), ("rmbook", "Remove book", rmbook),
]
PUBLIC = {"start", "help", "create", "ai", "done", "play", "stop", "result", "top", "refer", "streak", "setpromo", "html"}

async def setup(app):
    await app.bot.set_my_commands([BotCommand(c, d) for c, d, _ in COMMANDS if c in PUBLIC])
    if DAILY_CHAT:
        app.job_queue.run_daily(daily, dtime(hour=8, minute=0), name="daily")

def main():
    app = Application.builder().token(TOKEN).post_init(setup).build()
    for name, _, fn in COMMANDS:
 app.add_handler(CommandHandler("ai_toggle", ai_toggle)) ```
app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_menu, pattern=r"^m:"))
    app.add_handler(CallbackQueryHandler(on_shop, pattern=r"^s:"))
    app.add_handler(CallbackQueryHandler(on_order, pattern=r"^o:"))
    app.add_handler(CallbackQueryHandler(on_admin, pattern=r"^a:"))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.POLL, on_poll))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Document.ALL, on_book))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(PollAnswerHandler(on_answer))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
