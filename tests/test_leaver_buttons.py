"""30 Nov: one-tap buttons on the "members left" list. Stand-in bot and libraries, dummy token, temp folder,
made-up members; nothing is sent anywhere."""
import os, subprocess, sys, tempfile
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = "123456789:" + "A" * 35
CHILD = r'''
import sys, json, time
from datetime import datetime
from urllib.parse import urlsplit, parse_qs
from unittest.mock import MagicMock
sys.path.insert(0, sys.argv[1])

class Button:
    def __init__(self, text, url=None): self.text, self.url = text, url
class Markup:
    def __init__(self): self.rows = []
    def row(self, *b): self.rows.append(b)
telebot = MagicMock()
for kind in ("message_handler", "callback_query_handler", "chat_member_handler"):  # decorators hand the real function back
    getattr(telebot.TeleBot.return_value, kind).side_effect = lambda *a, **k: (lambda f: f)
telebot.types.InlineKeyboardMarkup = Markup
telebot.types.InlineKeyboardButton = Button
sys.modules.update(telebot=telebot, pytz=MagicMock())
import bot

assert bot.DB_FILE == "query_bot_db.json", "test must not touch live data"
time.sleep = lambda s: None

MESSAGE = """Hi! I see that ur subscription has run out.
If you found the channel useful and would like to re-subscribe please use the following discount code-

For 3 month place code - 10
For 6 month place code - 15
For 12 month place code - 20

For 10,15 and 20% flat off respectively.

At checkout, enter 10, 15 or 20 in the 'Coupon code' box, as per your plan.

Link: https://cosmofeed.com/vig/683f9c20f8156300136290a1

Thanks!"""
assert bot.LEAVER_MESSAGE == MESSAGE

class Refused(Exception):
    def __init__(self, code, retry=None):
        super().__init__(f"error {code}")
        self.error_code = code
        self.result_json = {"parameters": {"retry_after": retry}}

sent = []          # (chat or "reply", text, options) that "arrived"
tried = []
fail = lambda chat, text, options: None
def deliver(chat, text, options):
    tried.append((chat, text, options))
    fail(chat, text, options)
    sent.append((chat, text, options))
bot.bot.send_message = lambda chat, text, **o: deliver(chat, text, o)
bot.bot.reply_to = lambda message, text, **o: deliver("reply", text, o)

def member(i, username="auto", back=False, how="plan ended", name=None, ts=None):
    e = {"user_id": 1000 + i, "username": f"member_{i:03d}" if username == "auto" else username,
         "name": name or f"Test {i}", "ts": ts or time.time() - i, "how": how}
    if back:
        e["back"] = time.time()
    return e

def reset(entries):
    sent.clear(); tried.clear()
    bot.db["left"] = entries
    bot.db.pop("leavers_sent", None)

def run():
    bot.report_leavers(datetime(2026, 11, 30, 16, 45))

def buttons(options):
    m = options.get("reply_markup")
    if not m:
        return []
    assert all(len(r) == 1 for r in m.rows), "one button per row"
    return [r[0] for r in m.rows]

# 1. buttons, order, labels, link, members back, every reason; no extra DM when all have usernames
es = [member(1, how="left on their own"), member(2, how="removed by an admin"), member(3, back=True), member(4)]
reset(es); run()
assert len(sent) == 1 and sent[0][0] == bot.DOC_ID
_, text, o = sent[0]
assert o["parse_mode"] == "HTML" and o["disable_web_page_preview"] is True
b = buttons(o)
assert [x.text for x in b] == ["✉️ @member_001", "✉️ @member_002", "✉️ @member_004"]
for x, u in zip(b, ["member_001", "member_002", "member_004"]):
    p = urlsplit(x.url)
    assert (p.scheme, p.netloc, p.path) == ("https", "t.me", "/" + u)
    assert parse_qs(p.query) == {"text": [MESSAGE]} and " " not in x.url and "+" not in x.url
assert text == "\n".join(["\U0001f64f Doc, 3 members left the group today:"]
    + [bot.leaver_line(e) for e in (es[0], es[1], es[3])]
    + ["\n\U0001f389 Already back: @member_003", "\nTap a name to open their chat." + bot.BUTTON_HINT])
assert all(e["reported"] for e in es)
run(); assert len(sent) == 1, "once a day"

# 2. only back members: unchanged text, no buttons, no extra DM
reset([member(1, back=True), member(2, "", back=True)]); run()
assert len(sent) == 1 and not buttons(sent[0][2]) and "Tap a name" not in sent[0][1]

# 3. no username / unusable username: one extra DM with just the message, after the list
reset([member(1), member(2, ""), member(3, ""), member(4, "share")]); run()
assert len(sent) == 2 and [x.text for x in buttons(sent[0][2])] == ["✉️ @member_001"]
assert sent[1] == (bot.DOC_ID, MESSAGE, {"disable_web_page_preview": True})
reset([member(1, "")]); run()
assert len(sent) == 2 and not buttons(sent[0][2]) and sent[0][1].endswith("Tap a name to open their chat.")
long_name = "abcdefghij" * 3 + "ab"
label, url = bot.leaver_button(member(1, long_name))
assert len(label) <= 40 and len(url) <= 2048

# 4. the same member twice gets one button and no copy DM
a = member(1); reset([a, dict(a, ts=a["ts"] - 50)]); run()
assert len(sent) == 1 and len(buttons(sent[0][2])) == 1

# 5. long list: split on whole lines, buttons match lines, within caps, nothing lost or repeated
es = [member(i) for i in range(150)] + [member(i, back=True, name="&<>" * 20, username="") for i in range(200, 400)]
reset(es); run()
assert len(sent) > 1
lines, labels = [], []
for _, text, o in sent:
    assert bot.text_size(text) <= 3400
    mine = [x.text.split("@")[1] for x in buttons(o)]
    here = [l.split(">@")[1].split("<")[0] for l in text.split("\n") if l.startswith("• ")]
    assert mine == here
    labels += mine; lines += here
    m = buttons(o)
    assert len(m) <= 100 and bot.markup_size([(x.text, x.url) for x in m]) <= 9500
assert labels == [f"member_{i:03d}" for i in range(150)]
everything = "\n".join(t for _, t, _ in sent)
assert everything.count("&amp;&lt;&gt;" * 20) == 200 and everything.count("Tap a name") == 1
assert everything.count("Already back") == 1

# 6. buttons refused: that part goes once without them, and nothing is repeated
def no_buttons(chat, text, o):
    if "reply_markup" in o: raise Refused(400)
fail = no_buttons
reset([member(i) for i in range(40)]); run()
assert len(tried) == 2 * len(sent) and all(not buttons(o) for _, _, o in sent)
assert "button" not in "".join(t for _, t, _ in sent)
assert "".join(t for _, t, _ in sent).count("• ") == 40
assert all(e["reported"] for e in bot.db["left"])

# 7. no clear answer (timeout) or server error: never resent, stays marked
for error in (TimeoutError("slow"), Refused(502)):
    def broken(chat, text, o, error=error): raise error
    fail = broken
    reset([member(1), member(2, "")]); run()
    assert len(tried) == 1 and not sent and all(e["reported"] for e in bot.db["left"])

# 8. clearly refused twice: kept for tomorrow, saved to the file
def all_refused(chat, text, o): raise Refused(403)
fail = all_refused
reset([member(1)]); run()
assert len(tried) == 2 and "reported" not in bot.db["left"][0]
assert "reported" not in json.load(open(bot.DB_FILE))["left"][0]
fail = lambda *a: None
bot.report_leavers(datetime(2026, 12, 1, 16, 45))
assert len(sent) == 1 and bot.db["left"][0]["reported"] == "2026-12-01"

# 9. only the refused part comes back tomorrow; the other parts still go
def second_part(chat, text, o):
    if "@member_020<" in text: raise Refused(400)
fail = second_part
reset([member(i) for i in range(40)]); run()
kept = {e["username"] for e in bot.db["left"] if "reported" not in e}
arrived = "".join(t for _, t, _ in sent)
assert "member_020" in kept and len(sent) >= 2
assert all((f"@{e['username']}<" in arrived) != (e["username"] in kept) for e in bot.db["left"])

# 10. "too many requests": waits and tries once more, with buttons, one copy only
count = []
def busy(chat, text, o):
    count.append(1)
    if len(count) == 1: raise Refused(429, 3)
fail = busy
reset([member(1)]); run()
assert len(sent) == 1 and buttons(sent[0][2]) and len(tried) == 2

# 11. the copy DM failing, or building a button failing, never stops the list
def no_copy(chat, text, o):
    if text == MESSAGE: raise TimeoutError()
fail = no_copy
reset([member(1, "")]); run()
assert len(sent) == 1 and bot.db["left"][0]["reported"]
fail = lambda *a: None
good = bot.leaver_button
bot.leaver_button = lambda e: 1 / 0
reset([member(1)]); run()
assert len(sent) == 2 and "member_001" in sent[0][1] and sent[1][1] == MESSAGE and "button" not in sent[0][1]
bot.leaver_button = good
good = bot.keyboard
bot.keyboard = lambda b: 1 / 0
reset([member(1)]); run()
assert len(sent) == 2 and "member_001" in sent[0][1] and sent[1][1] == MESSAGE and "button" not in sent[0][1]
bot.keyboard = good

# 12. /left: replies with the same buttons; extra copy goes to Doc only; empty answer unchanged
msg = MagicMock(); msg.text = "/left 30"
reset([member(1), member(2, ""), member(3, how="left on their own")]); bot.left_lately(msg)
assert [s[0] for s in sent] == ["reply", bot.DOC_ID] and len(buttons(sent[0][2])) == 2
assert sent[0][1].startswith("\U0001f64f 3 left in the last 30 days:")
reset([]); bot.left_lately(msg)
assert sent == [("reply", "\U0001f64f Nobody has left in the last 30 days.", {})]
assert not [s for s in sent if s[0] not in ("reply", bot.DOC_ID)]
print("leaver buttons test passed")
'''
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, REPO], env=dict(os.environ, BOT_TOKEN=FAKE, DATA_DIR=tmp, JOINS_KEY=""),
                       cwd=tmp, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "leaver buttons test passed" in r.stdout, (r.stdout + r.stderr)[-4000:]
print("leaver buttons test passed")
