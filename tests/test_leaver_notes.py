"""26 Dec: the plan-ended note with a "Done" tick. Stand-in bot and libraries, dummy token, temp folder,
made-up members; nothing is sent anywhere."""
import os, subprocess, sys, tempfile
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = "123456789:" + "A" * 35
CHILD = r'''
import sys, time
from datetime import datetime
from unittest.mock import MagicMock
sys.path.insert(0, sys.argv[1])

class Button:
    def __init__(self, text, url=None, callback_data=None): self.text, self.url, self.callback_data = text, url, callback_data
class Markup:
    def __init__(self): self.keyboard = []
    def row(self, *b): self.keyboard.append(list(b))
telebot = MagicMock()
for kind in ("message_handler", "callback_query_handler", "chat_member_handler"):
    getattr(telebot.TeleBot.return_value, kind).side_effect = lambda *a, **k: (lambda f: f)
telebot.types.InlineKeyboardMarkup = Markup
telebot.types.InlineKeyboardButton = Button
sys.modules.update(telebot=telebot, pytz=MagicMock())
import bot
assert bot.DB_FILE == "query_bot_db.json", "test must not touch live data"
time.sleep = lambda s: None

sent = []
bot.bot.send_message = lambda chat, text, **o: sent.append((chat, text, o))
bot.bot.reply_to = lambda message, text, **o: sent.append(("reply", text, o))
day, night = datetime(2026, 12, 26, 11, 0), datetime(2026, 12, 26, 23, 0)

def member(i, how="plan ended", age=600, username="auto", **more):
    return dict({"user_id": 1000 + i, "username": f"member_{i:03d}" if username == "auto" else username,
                 "name": f"Test {i}", "ts": time.time() - age, "how": how}, **more)

def reset(entries):
    sent.clear()
    bot.db["left"] = entries
    for key in ("note_sent_at", "leavers_sent"):
        bot.db.pop(key, None)

# only plan-ended members who are still gone; daytime; settled; grouped; once
reset([member(1), member(2, "left on their own"), member(3, back=time.time()), member(4, age=2 * 86400), member(5, username="")])
bot.note_leavers(night); assert not sent
bot.note_leavers(day)
assert len(sent) == 2 and sent[0][0] == bot.DOC_ID and sent[1][1] == bot.LEAVER_MESSAGE
rows = sent[0][2]["reply_markup"].keyboard
assert [[b.callback_data for b in r] for r in rows] == [[None, "ldone:1001"], ["ldone:1005"]]
assert rows[0][0].url.startswith("https://t.me/member_001?text=")
sent.clear(); bot.db["left"].append(member(6)); bot.note_leavers(day); assert not sent, "at most hourly"
bot.db["note_sent_at"] -= 3601; bot.note_leavers(day)
assert len(sent) == 1 and "member_006" in sent[0][1] and "member_001" not in sent[0][1]
reset([member(1, age=10)]); bot.note_leavers(day); assert not sent, "waits to group"

# Done: only Doc; the row goes; the member drops off the daily list and /left
reset([member(1), member(2)])
bot.note_leavers(day)
call = MagicMock(); call.data = "ldone:1001"; call.message.reply_markup = sent[0][2]["reply_markup"]
call.from_user.id = 5; bot.leaver_done(call); assert "done" not in bot.db["left"][0]
call.from_user.id = bot.DOC_ID; bot.leaver_done(call)
assert bot.db["left"][0]["done"] and "done" not in bot.db["left"][1]
left = bot.bot.edit_message_reply_markup.call_args.kwargs["reply_markup"].keyboard
assert [r[-1].callback_data for r in left] == ["ldone:1002"]
sent.clear(); bot.report_leavers(datetime(2026, 12, 26, 16, 45))
assert "member_002" in sent[0][1] and "member_001" not in sent[0][1]
msg = MagicMock(); msg.text = "/left"; sent.clear(); bot.left_lately(msg)
assert "member_002" in sent[0][1] and "member_001" not in sent[0][1]

# long batch: split within the caps, nobody lost
reset([member(i) for i in range(25)]); bot.note_leavers(day)
assert len(sent) >= 3
ids = []
for _, text, o in sent:
    k = o["reply_markup"].keyboard
    assert bot.text_size(text) <= 4096 and len(k) <= 10
    assert bot.markup_size([(b.text, b.url or b.callback_data) for r in k for b in r]) <= 9500
    ids += [r[-1].callback_data for r in k]
assert len(ids) == len(set(ids)) == 25

# refused by Telegram: tried again with the next note
class Refused(Exception):
    error_code = 403
def no(*a, **k): raise Refused()
bot.bot.send_message = no
reset([member(1)]); bot.note_leavers(day); assert "noted" not in bot.db["left"][0]
print("leaver notes test passed")
'''
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, REPO], env=dict(os.environ, BOT_TOKEN=FAKE, DATA_DIR=tmp, JOINS_KEY=""),
                       cwd=tmp, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "leaver notes test passed" in r.stdout, (r.stdout + r.stderr)[-4000:]
print("leaver notes test passed")
