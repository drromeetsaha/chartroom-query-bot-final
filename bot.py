import hide_token
hide_token.install()  # no output may ever carry the bot token; must come before telebot sets up its logging
import os
import re
import html
import json
import time
import threading
from urllib.parse import quote
import telebot
from telebot import types
from datetime import datetime, timedelta
import pytz
from stock_tags import tags as stock_tags, find_stocks, SKIP

BOT_TOKEN = os.environ["BOT_TOKEN"]  # set in Railway Variables
bot = telebot.TeleBot(BOT_TOKEN)

CHAT_ID = -1002599963619
DOC_ID = 570458138
DISCUSSION_TOPIC = 20972
QUERY_TOPIC = 5210

IST = pytz.timezone('Asia/Kolkata')

NSE_HOLIDAYS = [
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26",
    "2026-03-31", "2026-04-03", "2026-04-14", "2026-05-01",
    "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02",
    "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25",
    # 2027 PROVISIONAL (20 Dec 2026, NSE circular not out yet): only dates every source agrees on; replace with NSE's list when published
    "2027-01-26", "2027-03-26", "2027-04-14", "2027-10-29",
]

WINDOW_END_MINUTES = 15 * 60 + 30   # queries are taken 12:00 AM - 3:30 PM IST
NOTE_LIFETIME = 60                  # (no longer used: bot messages are never deleted)
OFFER_LIFETIME = 10 * 60            # "forward at the next window?" buttons expire (message stays, buttons removed)

# Weekly counts and saved queries live on a Railway volume so restarts don't reset them
DB_FILE = "/app/data/query_bot_db.json" if os.path.isdir("/app/data") else "query_bot_db.json"
lock = threading.Lock()
offers = {}      # offer message id -> pending yes/no choice
expiries = []    # (expire_at, message_id) of offers whose buttons are removed; bot messages are never deleted


def load_db():
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    data.setdefault("user_queries", {})
    data.setdefault("saved", [])
    data.setdefault("forwarded", {})  # forwarded message id -> who asked, so Doc's reply can tag them
    return data


def save_db():
    tmp = DB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DB_FILE)


db = load_db()


def get_current_ist():
    return datetime.now(IST)


def is_trading_day(d):
    return d.weekday() < 5 and d.strftime("%Y-%m-%d") not in NSE_HOLIDAYS


def in_query_window(now):
    return is_trading_day(now.date()) and now.hour * 60 + now.minute <= WINDOW_END_MINUTES


def next_window_start(now):
    """12:00 AM IST of the next trading day after today."""
    d = now.date() + timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return IST.localize(datetime(d.year, d.month, d.day, 0, 0))


def week_start_of(dt):
    """Monday of dt's week as YYYY-MM-DD."""
    return (dt.date() - timedelta(days=dt.weekday())).strftime("%Y-%m-%d")


def has_query_in_week(user_id, week_start):
    data = db["user_queries"].get(str(user_id), {})
    return data.get("week_start") == week_start and data.get("week_count", 0) >= 1


def record_query(user_id, week_start):
    data = db["user_queries"].setdefault(str(user_id), {})
    if data.get("week_start") != week_start:
        data["week_start"] = week_start
        data["week_count"] = 0
    data["week_count"] = data.get("week_count", 0) + 1
    save_db()


def asked_in_week(user_id, week_start):
    """What the member asked in that week's forwarded queries, for the limit note: "LTF", "LTF and TCS"."""
    names = []
    for e in sorted(db["forwarded"].values(), key=lambda e: e["ts"]):
        if e["user_id"] != user_id or week_start_of(datetime.fromtimestamp(e["ts"], IST)) != week_start:
            continue
        what = e.get("stocks") or [t.upper() for t in _words(e.get("tags", ""))] or ([e["text"]] if e.get("text") else [])
        names += [w for w in what if w not in names]
    return " and ".join(names[:3])


def used_note(user_id, week_start, which="this week's"):
    asked = asked_in_week(user_id, week_start)
    if asked:
        return f"🙏 Sorry, {which} query has already been used for {asked}."
    return f"🙏 Sorry, you've already used {which} query."


def when_text(target, now):
    if target.date() == now.date() + timedelta(days=1):
        return f"12:00 AM tomorrow ({target.strftime('%A')})"
    return f"12:00 AM on {target.strftime('%A')}"


def send_note(message, text, lifetime=NOTE_LIFETIME, markup=None):
    """Reply in Discussion. The note stays; an offer's buttons are removed after `lifetime` seconds."""
    sent = bot.send_message(
        CHAT_ID, text,
        message_thread_id=DISCUSSION_TOPIC,
        reply_to_message_id=message.message_id,
        reply_markup=markup,
    )
    if lifetime and markup is not None:
        with lock:
            expiries.append((time.time() + lifetime, sent.message_id))
    return sent


def remember_forward(sent, user_id, username, query_text=""):
    """Keeps who asked each forwarded query (and which stock) for 30 days, so the member can be tagged under Doc's reply."""
    with lock:
        what = " ".join(query_text.split())
        db["forwarded"][str(sent.message_id)] = {"user_id": user_id, "name": username, "ts": time.time(),
                                                 "tags": stock_tags(query_text),
                                                 "stocks": [s.upper() for s in find_stocks(query_text)],
                                                 "text": (what[:30].rstrip() + "…") if len(what) > 30 else what}
        cut = time.time() - 30 * 86400
        db["forwarded"] = {k: v for k, v in db["forwarded"].items() if v["ts"] > cut}
        a = db.setdefault("activity", {}).setdefault(str(user_id), {})
        a["q"] = a.get("q", 0) + 1  # queries forwarded, for the note when a member leaves
        save_db()


def post_link(message_id):
    return f"https://t.me/c/{str(CHAT_ID).replace('-100', '', 1)}/{message_id}?thread={QUERY_TOPIC}"


def record_doc_view(messages, head):
    """Remembers where Doc last answered each stock here (90 days), for the private summary when someone asks about it again."""
    try:
        r = next((m.reply_to_message for m in messages if m.reply_to_message), None)
        stocks = stock_words(head) or stock_words((r.text or r.caption or "") if r else "")
        if not stocks:
            return
        with lock:
            views = db.setdefault("doc_views", {})
            for w in stocks:
                views[w] = {"ts": time.time(), "id": messages[0].message_id, "head": head[:60]}
            cut = time.time() - 90 * 86400
            db["doc_views"] = {k: v for k, v in views.items() if v["ts"] > cut}
            save_db()
    except Exception as e:
        print("could not record Doc's answer:", type(e).__name__)


def doc_summary(username, query_text, user_id=None, query_link=None):
    """Private packet for Doc (never posted in the group) when a query is forwarded: the member's query, what he last answered
    on that stock here (date, first line, link), the link to the forwarded chart query, and an earlier open query of the same
    member on the stock (last 3 days, not yet tagged). "" when he never answered the stock."""
    views = db.get("doc_views", {})
    lines = []
    for s in find_stocks(query_text, fallback=False):
        w = re.sub(r"[^a-z0-9]", "", s.lower())
        v = next((x for k, x in views.items() if _same_stock(k, w)), None)
        if not v:
            continue
        when = datetime.fromtimestamp(v["ts"], IST).strftime("%d %b")
        first = " ".join((v.get("head") or "").split())[:60]
        lines.append(f"{s.upper()}: you last answered here on {when}" + (f': "{first}"' if first else "") + "\n" + post_link(v["id"]))
        if user_id is not None:
            cut = time.time() - 3 * 86400
            for e in db.get("forwarded", {}).values():
                if (e.get("user_id") == user_id and not e.get("tagged") and e.get("ts", 0) > cut
                        and any(_same_stock(re.sub(r"[^a-z0-9]", "", x.lower()), w) for x in e.get("stocks", []))):
                    lines.append(f"They also have an earlier open query on {s.upper()}: {e.get('text', '')}")
                    break
    if not lines:
        return ""
    top = f"\U0001f4ce Query from {username}: {' '.join(query_text.split())[:200]}\n"
    if query_link:
        top += f"Chart query: {query_link}\n"
    return top + "\n".join(lines)


def forward_query(username, query_text, saved_at=None, user_id=None, photo=None, silent=None):
    text = f"📌 Query from {username}\n\n{query_text}".strip()
    if saved_at:
        text += f"\n\n(saved on {saved_at})"
    # saved queries go out at midnight, so they arrive silently
    if photo:  # a chart the member posted, sent on by Doc with /forward
        sent = bot.send_photo(CHAT_ID, photo, caption=text[:1024], message_thread_id=QUERY_TOPIC)
    else:
        sent = bot.send_message(CHAT_ID, text, message_thread_id=QUERY_TOPIC, disable_notification=bool(saved_at) if silent is None else silent)
    if user_id:
        try:
            note = doc_summary(username, query_text, user_id=user_id, query_link=post_link(sent.message_id) if photo else None)
            if note:
                bot.send_message(DOC_ID, note, disable_web_page_preview=True)
        except Exception as exc:
            print("Private summary for Doc failed:", type(exc).__name__)
        remember_forward(sent, user_id, username, query_text)


# "#query" used as advice, not as a query: "Pls use #query stock name", "Try #query mcx", "#query krke dalo"
INSTRUCTION_RE = re.compile(r"\b(use|try|post|ask|pls|please|plz|via|through|bhejo|dalo|daalo)\s+(?:in\s+|at\s+|on\s+|it\s+)?#query\b"
                            r"|#query\s+(?:karo|kro|krke|karke|kar\s+ke|kar\s+do|me|mein|pe|topic)\b", re.I)


def display_name(user):
    """"@username" when the member has one; otherwise their first name (an "@Ravi" would tag nobody)."""
    return f"@{user.username}" if user.username else (user.first_name or "a member")


def is_real_query(message):
    """Doc never asks queries (his "#query" is always advice to a member); members' advice to each other is skipped too."""
    if message.from_user.id == DOC_ID:
        return False
    replying_to_member = (message.reply_to_message is not None and message.reply_to_message.from_user is not None
                          and message.reply_to_message.from_user.id not in (message.from_user.id, DOC_ID)  # replies to Doc are real queries
                          and message.reply_to_message.message_id != DISCUSSION_TOPIC)
    if replying_to_member and INSTRUCTION_RE.search(message.text):
        return False
    return True


@bot.message_handler(func=lambda message: message.text and '#query' in message.text.lower()
                     and message.message_thread_id == DISCUSSION_TOPIC and is_real_query(message))
def handle_query(message):
    user_id = message.from_user.id
    username = display_name(message.from_user)
    now = get_current_ist()
    query_text = message.text.replace("#query", "").replace("#Query", "").replace("#QUERY", "").strip()

    print(f"\n🔍 Caught #query from {username}")

    open_now = in_query_window(now)
    target = now if open_now else next_window_start(now)
    week = week_start_of(target)

    with lock:
        saved = next((s for s in db["saved"] if s["user_id"] == user_id and not s.get("sent")
                      and s["target"] > now.timestamp()), None)
        used_week = has_query_in_week(user_id, week)

    try:
        if saved:
            what = " ".join(saved["text"].split())
            what = (what[:30].rstrip() + "…") if len(what) > 30 else what
            day = datetime.fromtimestamp(saved["target"], IST)
            day = f"tomorrow ({day.strftime('%A')})" if day.date() == now.date() + timedelta(days=1) else day.strftime("%A")
            send_note(message, f"🙏 You've already saved one query ({what}) for {day}. "
                               f"As it's 1 query per week, this one can't be added, sorry. Thank you for understanding!")
            return
        if used_week:
            send_note(message, used_note(user_id, week) + " Your next one opens on Monday.\n"
                               "Meanwhile, #view stockname shows Doc's latest views. Thank you for understanding!")
            print(f"⚠️ Weekly limit reached for {username}")
            return
        if open_now:
            forward_query(username, query_text, user_id=user_id)
            # Record only after a successful forward, so a failed send doesn't use up the weekly query
            with lock:
                record_query(user_id, week)
            print(f"✅ Forwarded query: {query_text[:50]}...")
            return

        # Outside the window: ask whether to forward it when the next window opens
        reason = ("Today's query window has closed (12:00 AM–3:30 PM on market days)."
                  if is_trading_day(now.date()) else "Queries are taken on market days only.")
        markup = types.InlineKeyboardMarkup()
        markup.row(types.InlineKeyboardButton("✅ Yes, forward it", callback_data="qsave"),
                   types.InlineKeyboardButton("No, thanks", callback_data="qskip"))
        offer = send_note(message, f"🙏 {reason} Shall I forward this query to Doc at {when_text(target, now)}?",
                          lifetime=OFFER_LIFETIME, markup=markup)
        with lock:
            offers[offer.message_id] = {"user_id": user_id, "username": username, "text": query_text,
                                        "target": target.timestamp(), "asked": now.strftime("%d %b, %I:%M %p")}
        print(f"🕒 Outside window - offered to save query from {username}")
    except Exception as e:
        print(f"❌ ERROR: {e}\n")


DOC_FORWARD_STRIP = re.compile(r"@romeetsaha\b|#query\b", re.I)


@bot.message_handler(commands=["forward"])
def forward_for_member(message):
    """Doc replies /forward to a member's message: it goes to the Query topic as that member's query, with no limit
    (even if they've used this week's), and counts as their query for the week. "/forward tao usdt" uses his words."""
    if not message.from_user or message.from_user.id != DOC_ID or message.chat.id != CHAT_ID:
        return
    try:
        bot.delete_message(CHAT_ID, message.message_id)  # only Doc's typed command; bot messages stay
    except Exception:
        pass
    asked = message.reply_to_message
    if (asked is None or asked.message_id == message.message_thread_id or not asked.from_user
            or asked.from_user.is_bot or asked.from_user.id == DOC_ID):
        doc_note(message, "🙏 Doc, please send /forward as a reply to the member's message.")
        return
    parts = (message.text or "").split(None, 1)
    query_text = parts[1] if len(parts) > 1 else (asked.text or asked.caption or "")
    query_text = "\n".join(" ".join(line.split()) for line in DOC_FORWARD_STRIP.sub(" ", query_text).split("\n")).strip()
    photo = asked.photo[-1].file_id if asked.photo else None
    if not query_text and not photo:
        doc_note(message, "🙏 Doc, that message has no text. Please send /forward followed by the stock name.")
        return
    user_id = asked.from_user.id
    username = display_name(asked.from_user)
    try:
        forward_query(username, query_text, user_id=user_id, photo=photo)
        with lock:
            record_query(user_id, week_start_of(get_current_ist()))
        bot.send_message(CHAT_ID, "✅ Doc has forwarded your query to the Query topic 🙏",
                         message_thread_id=message.message_thread_id, reply_to_message_id=asked.message_id)
        print(f"📨 Doc forwarded a query from {username}")
    except Exception as e:
        print(f"❌ Could not forward for Doc: {e}")
        doc_note(message, "🙏 Doc, sorry, I couldn't forward that one. Please try again.")


@bot.message_handler(commands=["now"])
def send_saved_now(message):
    """Doc (15 Nov): /now in the Query or Discussion topic sends every saved query to the Query topic straight away
    (instead of waiting for 12:00 AM), so he can answer them in his spare evenings and weekends. They were already
    counted in the member's weekly query when saved, so nothing changes in the quota. Doc only; others are ignored."""
    if not message.from_user or message.from_user.id != DOC_ID or message.chat.id != CHAT_ID:
        return
    if message.message_thread_id not in (QUERY_TOPIC, DISCUSSION_TOPIC):
        return
    try:
        bot.delete_message(CHAT_ID, message.message_id)  # only Doc's typed command; bot messages stay
    except Exception:
        pass
    with lock:
        due = [s for s in db["saved"] if not s.get("sent")]
    sent_n = 0
    for s in due:
        name = s["username"] if s.get("display") else f"@{s['username']}"
        try:
            forward_query(name, s["text"], saved_at=s["asked"], user_id=s.get("user_id"), silent=False)
        except Exception as e:
            print(f"❌ /now could not forward a saved query from {name}: {e}")
            continue
        with lock:
            s["sent"] = True
            save_db()
        sent_n += 1
        time.sleep(0.5)
    failed = len(due) - sent_n
    text = ("🙏 Doc, there are no saved queries waiting right now." if not due else
            f"✅ Doc, I've sent {sent_n} saved {'query' if sent_n == 1 else 'queries'} to the Query topic."
            + (f" {failed} could not be sent; please try /now again." if failed else ""))
    doc_note(message, text)
    print(f"📨 /now: sent {sent_n} of {len(due)} saved queries")


def doc_note(message, text):
    """A short note to Doc in the topic he used; it stays."""
    try:
        bot.send_message(CHAT_ID, text, message_thread_id=message.message_thread_id)
    except Exception as e:
        print(f"❌ Could not send Doc a note: {e}")


def mention(entry):
    """'@username' for members with one; otherwise a name link that still notifies them."""
    name = entry["name"]
    if name.startswith("@"):
        return name
    return f'<a href="tg://user?id={entry["user_id"]}">{html.escape(name)}</a>'


albums = {}  # album id -> Doc's messages in it; an album arrives as one message per photo


@bot.message_handler(content_types=["text", "photo", "document"],
                     func=lambda m: m.message_thread_id == QUERY_TOPIC and m.from_user and m.from_user.id == DOC_ID)
def handle_doc_answer(message):
    """Doc answered a forwarded query. If his answer doesn't tag the member, tag them under it, so they're
    notified that their query was answered (Doc then never has to type the "#Symbol @member" header)."""
    if message.media_group_id:
        # wait for the whole album (the caption may be on any photo), then tag once
        with lock:
            first = message.media_group_id not in albums
            albums.setdefault(message.media_group_id, []).append(message)
        if first:
            threading.Timer(4, lambda g=message.media_group_id: answer_done(albums.pop(g, []))).start()
        return
    answer_done([message])


def answer_done(messages):
    head = (next((m.text or m.caption for m in messages if m.text or m.caption), "") or "").strip().split("\n")[0][:120]
    with lock:  # Doc's answers of the last 3 days, for the 3:30 PM check
        db.setdefault("doc_heads", []).append([time.time(), head.lower()])
        db["doc_heads"] = [h for h in db["doc_heads"] if h[0] > time.time() - 3 * 86400]
        r = next((m.reply_to_message for m in messages if m.reply_to_message), None)
        if r is not None and not _words(head):  # he replied under his old analysis: its stock counts as named
            extra = " ".join("#" + w for w in stock_words(r.text or r.caption or ""))
            db["doc_heads"][-1][1] = (db["doc_heads"][-1][1] + " " + extra).strip()
    key = next((str(m.reply_to_message.message_id) for m in messages
                if m.reply_to_message and str(m.reply_to_message.message_id) in db["forwarded"]), None)
    record_doc_view(messages, head)
    keys = [key] if key else open_query_for(messages)
    for k in keys:
        tag_member(k, messages)


def _words(text):
    return {w.lower() for w in re.findall(r"#(\w+)", text or "")}


def _plain(sym):
    return re.sub(r"[^a-z0-9]", "", (sym or "").lower())


def stock_words(text):
    """Stocks a post is about: its first line's "#Tags" plus any stock NAMED anywhere in it. Doc's older views are plain text
    ("MCX might be doing a Cup n Handle..."), not "#Mcx", so the tags alone never matched the member's query (20 Dec 2026)."""
    first = (text or "").strip().split("\n")[0]
    return _words(first) | {_plain(s) for s in find_stocks(text or "", limit=5, fallback=False) if _plain(s)}


def _same_stock(a, b):
    return a == b or len(min(a, b, key=len)) >= 4 and (a.startswith(b) or b.startswith(a))


def _query_stocks(e):
    return _words(e.get("tags", "")) | {_plain(x) for x in e.get("stocks", [])}


def _matching(entries, stocks):
    return [k for k, e in entries if any(_same_stock(a, b) for a in _query_stocks(e) for b in stocks if a and b)]


# an unknown first word can be stored as a query's "stock" ("can you ..."): these never count as naming it
_ORDINARY = {"can", "what", "this", "that", "now", "need", "stock", "level", "stuck", "how", "will", "from", "one", "new", "any",
             "are", "not", "has", "have", "its", "with", "should", "may", "analysis", "price", "support", "resistance", "last"}


def _named_exactly(entries, text):
    """Open queries whose own symbol is written as a word in the text, in any case ("view on mcx"). Exact words only."""
    words = {w for w in re.findall(r"[a-z0-9&]+", (text or "").lower()) if len(w) >= 3 and w not in SKIP and w not in _ORDINARY}
    return [k for k, e in entries if _query_stocks(e) & words]


def _parent_text(messages):
    r = next((m.reply_to_message for m in messages if m.reply_to_message), None)
    return (r.text or r.caption or "") if r else ""


def open_query_for(messages):
    """Doc answered by replying to his old analysis, or without a reply ("#Groww Akash As per our last analysis...").
    The open queries (last 7 days, not yet tagged) that his post is about. Tried in this order, stopping at the first that finds any:
    a member named in his first line; a stock in his first line; the old post he replied under (also when his own heading is only
    "#Update"); the rest of his post, only when it points to one stock. Several members asking about one stock are all tagged."""
    text = "\n".join(m.text or m.caption for m in messages if m.text or m.caption)
    head = text.strip().split("\n")[0][:120].lower()
    stocks = stock_words(head)
    cut = time.time() - 7 * 86400
    entries = [(k, e) for k, e in db["forwarded"].items() if not e.get("tagged") and e["ts"] >= cut]
    by_name = []
    for key, e in entries:
        name = e["name"].lstrip("@").lower()
        if len(name) >= 3 and re.search(r"(?<!\w)@?" + re.escape(name) + r"(?!\w)", head):
            by_name.append((key, e))
    if by_name:  # "#Mcx Amit": of Amit's open queries, the MCX one only
        return (_matching(by_name, stocks) or [k for k, _ in by_name])[:5]
    found = _matching(entries, stocks) or _named_exactly(entries, head)
    parent = _parent_text(messages)
    if not found and parent:
        found = _matching(entries, stock_words(parent)) or _named_exactly(entries, parent)
    if not found:
        found = sorted(set(_matching(entries, stock_words(text))) | set(_named_exactly(entries, text)))
        if len({frozenset(_query_stocks(db["forwarded"][k])) for k in found}) > 1:
            found = []  # two different stocks mentioned in passing: tagging either would be a guess
    return found[:5]


def answer_tag(messages):
    """'#Mcx' from Doc's answer, else from the old analysis he replied under, for a query that named no stock (a bare chart)."""
    for text in ("\n".join(m.text or m.caption for m in messages if m.text or m.caption), _parent_text(messages)):
        found = find_stocks(text, limit=2, fallback=False)
        if len(found) == 1:
            return "#" + _plain(found[0]).capitalize()
        if found:
            break  # more than one: no tag is better than a wrong one
    return ""


def tag_member(key, messages):
    with lock:
        entry = db["forwarded"].get(key)
        if not entry or entry.get("tagged") or not messages:
            return  # tagged once per query, even if Doc answers in several messages
        entry["tagged"] = True  # claimed now so a second message does not tag twice; released below if Telegram refuses
        save_db()
    for message in messages:
        answer = (message.text or message.caption or "").lower()
        if entry["name"].startswith("@") and re.search(re.escape(entry["name"].lower()) + r"(?!\w)", answer):
            return  # Doc already tagged them
        for e in (message.entities or message.caption_entities or []):
            if e.type == "text_mention" and e.user and e.user.id == entry["user_id"]:
                return
    head = ((entry.get("tags") or answer_tag(messages)) + " " + mention(entry)).strip()  # "#Kpittech @amitdelta19", Doc's own style
    for attempt in (1, 2):
        try:
            bot.send_message(CHAT_ID, f"{head} \U0001f64f Doc has answered your query \U0001f446",
                             message_thread_id=QUERY_TOPIC, reply_to_message_id=messages[0].message_id, parse_mode="HTML")
            print(f"🔔 Tagged {entry['name']} under Doc's answer")
            return
        except Exception as e:
            print(f"❌ Could not tag under Doc's answer: {type(e).__name__}")
            if attempt == 1:
                time.sleep(3)
    with lock:
        entry["tagged"] = False  # not delivered: his next message on it tries again
        save_db()


@bot.callback_query_handler(func=lambda call: call.data in ("qsave", "qskip"))
def handle_offer_choice(call):
    offer_id = call.message.message_id
    with lock:
        offer = offers.get(offer_id)
    if not offer:
        bot.answer_callback_query(call.id, "🙏 Sorry, this option has expired. Please post your #query again.")
        return
    if call.from_user.id != offer["user_id"]:
        bot.answer_callback_query(call.id, "🙏 Sorry, only the member who asked can choose this one.")
        return
    with lock:
        offers.pop(offer_id, None)
    try:
        if call.data == "qskip":
            bot.answer_callback_query(call.id, "👍 No problem.")
            bot.edit_message_text("👍 No problem, thank you 🙏", CHAT_ID, offer_id, reply_markup=None)
            return
        target = datetime.fromtimestamp(offer["target"], IST)
        week = week_start_of(target)
        with lock:
            if has_query_in_week(offer["user_id"], week):
                text = (used_note(offer["user_id"], week, "that week's").rstrip(".")
                        + ", so this one can't be saved. Thank you for understanding!")
            else:
                record_query(offer["user_id"], week)
                db["saved"].append({"user_id": offer["user_id"], "username": offer["username"], "display": True, "text": offer["text"],
                                    "target": offer["target"], "asked": offer["asked"], "sent": False})
                save_db()
                text = f"✅ Done! Your query will be forwarded to Doc at {when_text(target, get_current_ist())}. Thank you 🙏"
        bot.answer_callback_query(call.id)
        bot.edit_message_text(text, CHAT_ID, offer_id, reply_markup=None)
        print(f"💾 Query from {offer['username']}: {text}")
    except Exception as e:
        print(f"❌ ERROR: {e}\n")


def answered(e):
    """Doc tagged them, the bot tagged them under his answer, or a later message of his names the member or the stock."""
    if e.get("tagged"):
        return True
    name = e["name"].lstrip("@").lower()
    stocks = _words(e.get("tags", ""))
    for ts, head in db.get("doc_heads", []):
        if ts < e["ts"]:
            continue
        if len(name) >= 3 and name in head:
            return True
        if any(a == b or len(min(a, b, key=len)) >= 4 and (a.startswith(b) or b.startswith(a)) for a in stocks for b in _words(head)):
            return True
    return False


def remind_doc(now):
    """3:30 PM on market days, only if a query from today is still without Doc's answer: a private note with links."""
    today = now.strftime("%Y-%m-%d")
    if not is_trading_day(now.date()) or now.hour * 60 + now.minute < WINDOW_END_MINUTES or db.get("reminded") == today:
        return
    with lock:
        db["reminded"] = today
        save_db()
        missed = [(k, e) for k, e in db["forwarded"].items()
                  if datetime.fromtimestamp(e["ts"], IST).strftime("%Y-%m-%d") == today and not answered(e)]
    if not missed:
        return
    lines = [f'• <a href="https://t.me/c/{str(CHAT_ID)[4:]}/{QUERY_TOPIC}/{k}">{html.escape(e.get("tags") or "Query")} '
             f'({html.escape(e["name"])})</a>' for k, e in sorted(missed, key=lambda x: x[1]["ts"])]
    try:
        bot.send_message(DOC_ID, f"\U0001f64f Doc, {len(missed)} {'query' if len(missed) == 1 else 'queries'} from today "
                                 f"may still be waiting for your answer:\n" + "\n".join(lines),
                         parse_mode="HTML", disable_web_page_preview=True)
        print(f"🔔 Reminded Doc of {len(missed)} open queries")
    except Exception as e:
        print(f"❌ Could not send Doc the reminder (has he pressed Start in the bot's chat?): {e}")


def housekeeping():
    """Every 20 s: forward saved queries that are due, and remove the buttons of offers whose time is up (no bot message is deleted)."""
    while True:
        try:
            now_ts = time.time()
            with lock:
                due = [s for s in db["saved"] if not s.get("sent") and s["target"] <= now_ts]
                to_expire = {mid for t, mid in expiries if t <= now_ts}
                expiries[:] = [(t, mid) for t, mid in expiries if t > now_ts]
            for s in due:
                # queries saved before 27 Oct stored the bare name and were always shown with "@"
                name = s["username"] if s.get("display") else f"@{s['username']}"
                forward_query(name, s["text"], saved_at=s["asked"], user_id=s.get("user_id"))
                with lock:
                    s["sent"] = True
                    db["saved"] = [x for x in db["saved"] if not x.get("sent") or now_ts - x["target"] < 7 * 86400]
                    save_db()
                print(f"📤 Forwarded saved query from @{s['username']}")
            for mid in to_expire:
                with lock:
                    was_open = offers.pop(mid, None) is not None
                if not was_open:
                    continue  # already answered; buttons already gone
                try:
                    bot.edit_message_reply_markup(CHAT_ID, mid, reply_markup=None)
                except Exception:
                    pass
            remind_doc(get_current_ist())
            report_leavers(get_current_ist())
            note_leavers(get_current_ist())
        except Exception as e:
            print(f"❌ Housekeeping error: {e}")
        time.sleep(20)


# --- Members who leave (Doc, 3 Nov): a daily list for him, so he can send them a renewal link ---------------
COSMOFEED_BOT = 5261821877   # SuperProfile's bot removes members whose plan has ended
LEAVERS_AT = 16 * 60 + 45    # the day's list goes to Doc at 4:45 PM IST (every day: plans end on weekends too)
IN_GROUP = ("member", "administrator", "creator")

# One-tap buttons on that list (Doc, 30 Nov): each opens the member's chat with this message typed; Doc presses send.
LEAVER_MESSAGE = """Hi! I see that ur subscription has run out.
If you found the channel useful and would like to re-subscribe please use the following discount code-

For 3 month place code - 10
For 6 month place code - 15
For 12 month place code - 20

For 10,15 and 20% flat off respectively.

At checkout, enter 10, 15 or 20 in the 'Coupon code' box, as per your plan.

Link: https://cosmofeed.com/vig/683f9c20f8156300136290a1

Thanks!"""
BUTTON_HINT = " A ✉️ button opens their chat with the message typed; you press send."
# Same caps as tools/expiry_dm.py (Telegram's text limit is 4096; the button figures are cautious ones)
PAGE_CHARS = 3400        # list part size
MAX_BUTTONS = 100        # per message
MAX_MARKUP_BYTES = 9500  # reply_markup JSON per message
MAX_URL = 2048           # one button link
MAX_LABEL = 40           # characters in a button label
# letters, digits, underscore; 5 to 32; starts with a letter, does not end with an underscore
USERNAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,30}[A-Za-z0-9]")
# t.me paths that are Telegram features, not people
RESERVED = {"share", "proxy", "socks", "login", "joinchat", "addstickers", "addemoji", "addlist",
            "addtheme", "confirmphone", "setlanguage", "contact", "boost", "invoice", "giftcode"}


def note_activity(messages):
    """Sees every group message before the handlers: who wrote in Discussion, and when they were last active."""
    changed = False
    for m in messages:
        if m.chat.id != CHAT_ID or not m.from_user or m.from_user.is_bot or m.from_user.id == DOC_ID:
            continue
        with lock:
            a = db.setdefault("activity", {}).setdefault(str(m.from_user.id), {})
            if m.message_thread_id == DISCUSSION_TOPIC:
                a["d"] = a.get("d", 0) + 1
            a["last"] = datetime.fromtimestamp(m.date, IST).strftime("%Y-%m-%d")
        changed = True
    if changed:
        with lock:
            save_db()


def is_in(member):
    return member.status in IN_GROUP or (member.status == "restricted" and member.is_member)


@bot.chat_member_handler(func=lambda u: u.chat.id == CHAT_ID)
def member_changed(update):
    """Telegram tells the bot (an admin) whenever someone leaves, is removed, or joins."""
    user = update.new_chat_member.user
    if user.is_bot:
        return
    was_in, now_in = is_in(update.old_chat_member), is_in(update.new_chat_member)
    now = time.time()
    with lock:
        left = db.setdefault("left", [])
        if was_in and not now_in:
            by = update.from_user.id if update.from_user else user.id
            how = "plan ended" if by == COSMOFEED_BOT else "left on their own" if by == user.id else "removed by an admin"
            left.append({"user_id": user.id, "username": user.username or "",
                         "name": " ".join(filter(None, [user.first_name, user.last_name])), "ts": now, "how": how})
            print(f"👋 {display_name(user)} left the group ({how})")
        elif now_in and not was_in:
            joined = db.setdefault("joined", [])  # every join, for matching Superprofile payments to Telegram people
            joined.append({"user_id": user.id, "username": user.username or "",
                           "name": " ".join(filter(None, [user.first_name, user.last_name])), "ts": now})
            del joined[:-5000]
            back = [e for e in left if e["user_id"] == user.id and not e.get("back")]
            for e in back:
                e["back"] = now
            if back:
                print(f"🎉 {display_name(user)} came back")
        else:
            return
        db["left"] = [e for e in left if now - e["ts"] < 90 * 86400]
        save_db()


def leaver_line(e):
    who = (f'<a href="https://t.me/{e["username"]}">@{html.escape(e["username"])}</a>' if e["username"]
           else f'<a href="tg://user?id={e["user_id"]}">{html.escape(e["name"] or "a member")}</a>')
    a = db.get("activity", {}).get(str(e["user_id"]), {})
    seen = [f"{a['q']} {'query' if a['q'] == 1 else 'queries'}" if a.get("q") else "",
            f"{a['d']} Discussion msg{'s' if a['d'] != 1 else ''}" if a.get("d") else "",
            f"last active {datetime.strptime(a['last'], '%Y-%m-%d').strftime('%-d %b')}" if a.get("last") else ""]
    seen = " · ".join(s for s in seen if s)
    return f"• {who} ({e['how']})" + (f" · {seen}" if seen else "")


def markup_size(buttons):
    """Bytes of the keyboard as sent, one button per row (non-ASCII escaped, so never under-counted)."""
    return len(json.dumps({"inline_keyboard": [[{"text": t, "url": u}] for t, u in buttons]}).encode())


def leaver_button(e):
    """(label, link) that opens the member's chat with LEAVER_MESSAGE typed, or None without a usable @username."""
    u = (e.get("username") or "").removeprefix("@")
    if not USERNAME_RE.fullmatch(u) or u.lower() in RESERVED:
        return None
    url = f"https://t.me/{u}?text=" + quote(LEAVER_MESSAGE, safe="")
    label = f"✉️ @{u}"
    label = label if len(label) <= MAX_LABEL else label[:MAX_LABEL - 1] + "…"
    if len(url) > MAX_URL or markup_size([(label, url)]) > MAX_MARKUP_BYTES:
        return None
    return label, url


def keyboard(buttons):
    markup = types.InlineKeyboardMarkup()
    for label, url in buttons:
        markup.row(types.InlineKeyboardButton(label, url=url))
    return markup


def text_size(text):
    return len(text.encode("utf-16-le")) // 2  # how Telegram counts characters


def leaver_pages(entries, title):
    """-> (parts, copy_needed). The list split on whole lines, so each part's buttons match its own lines.
    A part is {"text", "plain" (the text if it goes without buttons), "buttons", "entries"}.
    copy_needed: someone still gone has no button, so Doc needs the message to copy."""
    gone = sorted((e for e in entries if not e.get("back")), key=lambda e: -e["ts"])
    back = [e for e in entries if e.get("back")]
    blocks, with_button, copy_needed = [], set(), False  # blocks: (line, button or None, entries on that line)
    for e in gone:
        line, button = leaver_line(e), None
        if e["user_id"] not in with_button:  # one button per member
            try:
                button = leaver_button(e)
            except Exception as ex:
                print(f"⚠️ Could not build a leaver button: {type(ex).__name__}")
            if button:
                with_button.add(e["user_id"])
            else:
                copy_needed = True
        blocks.append((line, button, [e]))
    chunk, on_line = "\n🎉 Already back: ", []
    for e in back:
        name = f'@{html.escape(e["username"])}' if e["username"] else html.escape(e["name"] or "a member")
        if on_line and text_size(chunk + ", " + name) > PAGE_CHARS:
            blocks.append((chunk, None, on_line))
            chunk, on_line = name, []
        else:
            chunk += (", " if on_line else "") + name
        on_line.append(e)
    if on_line:
        blocks.append((chunk, None, on_line))
    if gone:
        blocks.append(("\nTap a name to open their chat.", None, []))

    parts, cur = [], {"text": title, "plain": title, "buttons": [], "entries": []}
    for i, (line, button, on_line) in enumerate(blocks):
        hint = BUTTON_HINT if gone and with_button and i == len(blocks) - 1 else ""  # on the closing line only
        more = cur["buttons"] + ([button] if button else [])
        full = button and (len(more) > MAX_BUTTONS or markup_size(more) > MAX_MARKUP_BYTES)
        if cur["entries"] and (text_size(cur["text"] + "\n" + line + hint) > PAGE_CHARS or full):
            parts.append(cur)
            line = line.lstrip("\n")
            cur = {"text": line + hint, "plain": line, "buttons": [], "entries": []}
        else:
            cur["text"] += "\n" + line + hint
            cur["plain"] += "\n" + line
        cur["entries"] += on_line
        if button:
            cur["buttons"].append(button)
    parts.append(cur)
    return parts, copy_needed


def attempt(send, text, markup=None):
    """-> (delivered, Telegram's error code, or None if there was no clear answer)."""
    options = {"parse_mode": "HTML", "disable_web_page_preview": True}
    if markup:
        options["reply_markup"] = markup
    for again in (True, False):
        try:
            send(text, **options)
            return True, None
        except Exception as ex:
            code = getattr(ex, "error_code", None)
            print(f"❌ Could not send Doc the leavers list: {ex}")
            if code != 429 or not again:
                return False, code
            try:  # "too many requests": nothing arrived, so wait as asked and try once more
                wait = float(ex.result_json["parameters"]["retry_after"])
            except Exception:
                wait = 5
            time.sleep(min(max(wait, 1), 30))


def refused(code):
    """Telegram clearly said no, so nothing arrived and sending again cannot repeat it."""
    return code is not None and 400 <= code < 500


def send_leavers(send, entries, title):
    """Sends Doc the list through send(text, **options).
    -> (all parts delivered, entries on parts Telegram clearly refused)."""
    try:
        parts, copy_needed = leaver_pages(entries, title)
    except Exception as ex:
        print(f"❌ Could not build the leavers list: {ex}")
        return False, list(entries)
    lost, sent = [], 0
    for n, p in enumerate(parts):
        if n:
            time.sleep(1)
        markup = None
        try:
            markup = keyboard(p["buttons"]) if p["buttons"] else None
        except Exception as ex:
            print(f"⚠️ Could not build the leaver buttons: {type(ex).__name__}")
            copy_needed = True
        ok, code = attempt(send, p["text"] if markup else p["plain"], markup)
        if not ok and markup and refused(code) and code != 429:
            ok, code = attempt(send, p["plain"])  # once, without the buttons
        if ok:
            sent += 1
        elif refused(code):
            lost += p["entries"]
    if copy_needed and sent:
        try:  # for members without a button: just the message, ready to copy
            bot.send_message(DOC_ID, LEAVER_MESSAGE, disable_web_page_preview=True)
        except Exception as ex:
            print(f"❌ Could not send Doc the message to copy: {ex}")
    return sent == len(parts), lost


def report_leavers(now):
    """4:45 PM IST: the members who left since the last list (nothing is sent if nobody left)."""
    today = now.strftime("%Y-%m-%d")
    if now.hour * 60 + now.minute < LEAVERS_AT or db.get("leavers_sent") == today:
        return
    with lock:
        db["leavers_sent"] = today
        new = [e for e in db.get("left", []) if not e.get("reported")]
        for e in new:
            e["reported"] = today
        new = [e for e in new if not e.get("done")]  # ticked "Done" on a note: not listed again
        save_db()
    if not new:
        return
    gone = sum(1 for e in new if not e.get("back"))
    title = (f"\U0001f64f Doc, {gone} {'member' if gone == 1 else 'members'} left the group today:" if gone
             else "\U0001f64f Doc, nobody is missing today:")
    done, lost = send_leavers(lambda text, **options: bot.send_message(DOC_ID, text, **options), new, title)
    if done:
        print(f"🔔 Sent Doc today's leavers ({gone})")
    if lost:  # refused by Telegram, so Doc never got these: put them on tomorrow's list
        with lock:
            for e in lost:
                e.pop("reported", None)
            save_db()
        print(f"⚠️ {len(lost)} leaver entries not delivered; they stay for tomorrow's list")


# A short note by itself when a plan has ended and the member has left (Doc, 26 Dec), with a "Done" tick each.
NOTE_HOURS = (9, 21)     # daytime only, IST
NOTE_GAP = 60 * 60       # at most one note an hour
NOTE_SETTLE = 5 * 60     # wait a little, so removals made together arrive in one note
NOTE_MAX_AGE = 86400     # older leavers are on the 4:45 PM list and /left already
NOTE_PEOPLE = 10         # per message


def note_pages(entries):
    """-> [(entries, text, rows of buttons as (label, url or None, callback data or None))]."""
    pages, chunk, rows = [], [], []
    for e in entries:
        try:
            button = leaver_button(e)
        except Exception as ex:
            print(f"⚠️ Could not build a leaver button: {type(ex).__name__}")
            button = None
        done = f"ldone:{e['user_id']}"
        if button:
            row = [(button[0], button[1], None), ("✅ Done", None, done)]
        else:
            row = [(f"✅ Done: {e['username'] or e['name'] or 'a member'}"[:MAX_LABEL], None, done)]
        more = [(label, url or data) for r in rows + [row] for label, url, data in r]
        if chunk and (len(chunk) >= NOTE_PEOPLE or markup_size(more) > MAX_MARKUP_BYTES):
            pages.append((chunk, rows))
            chunk, rows = [], []
        chunk.append(e)
        rows.append(row)
    pages.append((chunk, rows))
    return [(c, "\n".join([f"\U0001f64f Doc, {'a plan has' if len(c) == 1 else 'these plans have'} ended and "
                           f"{'the member has' if len(c) == 1 else 'the members have'} left:"]
                          + [leaver_line(e) for e in c]
                          + ["\n✉️ opens their chat with the message typed; you press send. Tap ✅ when done."]), r)
            for c, r in pages]


def note_markup(rows):
    markup = types.InlineKeyboardMarkup()
    for row in rows:
        markup.row(*[types.InlineKeyboardButton(label, url=url) if url else
                     types.InlineKeyboardButton(label, callback_data=data) for label, url, data in row])
    return markup


def note_leavers(now):
    """Daytime, at most hourly: the members whose plan ended and who left, not yet noted or ticked."""
    if not NOTE_HOURS[0] <= now.hour < NOTE_HOURS[1]:
        return
    at = time.time()
    with lock:
        if at - db.get("note_sent_at", 0) < NOTE_GAP:
            return
        pending = [e for e in db.get("left", []) if e["how"] == "plan ended" and at - e["ts"] < NOTE_MAX_AGE
                   and not (e.get("back") or e.get("done") or e.get("noted"))]
        if not pending or at - min(e["ts"] for e in pending) < NOTE_SETTLE:
            return
        for e in pending:
            e["noted"] = at
        db["note_sent_at"] = at
        save_db()
    people = list({e["user_id"]: e for e in pending}.values())
    send = lambda text, **options: bot.send_message(DOC_ID, text, **options)
    lost, copy_needed = [], False
    for n, (chunk, text, rows) in enumerate(note_pages(people)):
        if n:
            time.sleep(1)
        ok, code = attempt(send, text, note_markup(rows))
        if not ok and refused(code) and code != 429:
            ok, code = attempt(send, text)  # once, without the buttons
        if not ok and refused(code):
            lost += [e["user_id"] for e in chunk]
        elif ok and any(len(row) == 1 for row in rows):
            copy_needed = True
    if copy_needed:
        try:
            bot.send_message(DOC_ID, LEAVER_MESSAGE, disable_web_page_preview=True)
        except Exception as ex:
            print(f"❌ Could not send Doc the message to copy: {ex}")
    if lost:  # refused by Telegram, so try again with the next note
        with lock:
            for e in pending:
                if e["user_id"] in lost:
                    e.pop("noted", None)
            save_db()


@bot.callback_query_handler(func=lambda call: (call.data or "").startswith("ldone:"))
def leaver_done(call):
    """Doc's "Done" tick: that member drops off later notes, the daily list and /left."""
    if call.from_user.id != DOC_ID:
        bot.answer_callback_query(call.id)
        return
    user_id = int(call.data.split(":", 1)[1])
    with lock:
        for e in db.get("left", []):
            if e["user_id"] == user_id:
                e["done"] = time.time()
        save_db()
    try:
        bot.answer_callback_query(call.id, "Marked as done. Thank you 🙏")
        markup = types.InlineKeyboardMarkup()  # the same buttons, without this member's row
        for row in call.message.reply_markup.keyboard:
            if not any(b.callback_data == call.data for b in row):
                markup.row(*row)
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=markup)
    except Exception as ex:
        print(f"⚠️ Could not update the note's buttons: {ex}")


@bot.message_handler(commands=["left"], func=lambda m: m.chat.type == "private" and m.from_user.id == DOC_ID)
def left_lately(message):
    """/left [days]: Doc's list of members who left in the last N days (default 7)."""
    parts = message.text.split()
    days = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 7
    recent = [e for e in db.get("left", []) if time.time() - e["ts"] < days * 86400]
    entries = [e for e in recent if not e.get("done")]
    if not entries:
        bot.reply_to(message, f"🙏 All done: no one is waiting from the last {days} days." if recent
                     else f"🙏 Nobody has left in the last {days} days.")
        return
    gone = sum(1 for e in entries if not e.get("back"))
    def send(text, **options):
        try:
            bot.reply_to(message, text, **options)
        except Exception as ex:
            if getattr(ex, "error_code", None) is not None:
                raise
            time.sleep(2)  # connection dropped: Doc asked for this list, so try once more
            bot.reply_to(message, text, **options)

    send_leavers(send,
                 entries, f"🙏 {gone} left in the last {days} days:")


def home_chat(message):
    """/start and /stats answer only in the ChartRoom group and Doc's private chat; silent elsewhere."""
    return message.chat.id in (CHAT_ID, DOC_ID)


@bot.message_handler(commands=['start'], func=home_chat)
def start(message):
    bot.reply_to(message, "🤖 ChartRoom Query Bot is active!")


@bot.message_handler(commands=['stats'], func=home_chat)
def stats(message):
    week_start = week_start_of(get_current_ist())
    count = len([uid for uid, data in db["user_queries"].items() if data.get("week_start") == week_start])
    pending = len([s for s in db["saved"] if not s.get("sent")])
    bot.reply_to(message, f"📊 Queries this week: {count}\n💾 Saved for the next window: {pending}")


def main():
    print("🚀 ChartRoom Query Bot is running...")
    print(f"Chat ID: {CHAT_ID}")
    print(f"Discussion Topic: {DISCUSSION_TOPIC}")
    print(f"Query Topic: {QUERY_TOPIC}")
    print(f"Query Window: 12:00 AM to 3:30 PM IST")
    print(f"Limit: 1 query per person per week (resets Monday)")
    print(f"Market Days Only (Mon-Fri, excluding NSE holidays); late queries can be saved for the next window")
    print(f"DB file: {DB_FILE} ({len(db['user_queries'])} members, {len([s for s in db['saved'] if not s.get('sent')])} saved queries)")
    print("="*60)
    try:  # "/forward" and "/now" in Doc's command menu in the group only; members don't see them
        bot.set_my_commands([types.BotCommand("forward", "Reply to a member's message to forward it as their query"),
                             types.BotCommand("now", "Send the saved queries to the Query topic now")],
                            scope=types.BotCommandScopeChatMember(CHAT_ID, DOC_ID))
    except Exception as e:
        print(f"⚠️ Could not set Doc's command menu: {e}")
    try:  # "/left" in Doc's private chat with the bot
        bot.set_my_commands([types.BotCommand("left", "Members who left lately (add days, e.g. /left 30)")],
                            scope=types.BotCommandScopeChat(DOC_ID))
    except Exception as e:
        print(f"⚠️ Could not set Doc's private command menu: {e}")
    try:  # Telegram only tells admin bots when members leave
        print(f"Leaver tracking: bot is {bot.get_chat_member(CHAT_ID, bot.get_me().id).status} in the group "
              f"({len(db.get('left', []))} leavers kept, {len(db.get('activity', {}))} members with activity)")
    except Exception as e:
        print(f"⚠️ Could not check the bot's admin status: {e}")
    bot.set_update_listener(note_activity)
    threading.Thread(target=housekeeping, daemon=True).start()
    bot.remove_webhook()
    bot.infinity_polling(allowed_updates=["message", "callback_query", "chat_member"])


# --- Join log for Doc's plan-expiry DM (20 Nov): a read-only, key-protected list of who joined and when ------
JOINS_KEY = os.environ.get("JOINS_KEY", "")


def serve_joins():
    """GET /joins?key=... returns the join log as JSON. Off unless JOINS_KEY (16+ chars) is set. Read-only."""
    import hmac
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlparse, parse_qs

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            key = (parse_qs(u.query).get("key") or [""])[0]
            if u.path != "/joins" or not hmac.compare_digest(key, JOINS_KEY):
                self.send_response(404); self.end_headers(); return
            with lock:
                body = json.dumps({"joined": db.get("joined", [])}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass  # never log the key

    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), H).serve_forever()


if len(JOINS_KEY) >= 16:
    threading.Thread(target=serve_joins, daemon=True).start()


if __name__ == "__main__":
    main()
