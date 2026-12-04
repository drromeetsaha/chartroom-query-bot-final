"""Bot messages are never deleted; only Doc's typed /forward and /now commands are. Stand-in bot and libraries, dummy token, temp folder; nothing is sent."""
import os, subprocess, sys, tempfile
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = "123456789:" + "A" * 35
CHILD = r'''
import sys, time, re
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
sys.path.insert(0, sys.argv[1])
class Button:
    def __init__(self, text, url=None, callback_data=None): self.text = text
class Markup:
    def __init__(self): self.rows = []
    def row(self, *b): self.rows.append(b)
telebot = MagicMock()
for kind in ("message_handler", "callback_query_handler", "chat_member_handler"):
    getattr(telebot.TeleBot.return_value, kind).side_effect = lambda *a, **k: (lambda f: f)
telebot.types.InlineKeyboardMarkup = Markup
telebot.types.InlineKeyboardButton = Button
sys.modules.update(telebot=telebot, pytz=MagicMock())
import bot
assert bot.DB_FILE == "query_bot_db.json"
b = bot.bot
src = open(bot.__file__).read()
assert re.findall(r"delete_messages?\(.*", src) == ["delete_message(CHAT_ID, message.message_id)  # only Doc's typed command; bot messages stay"] * 2
assert not hasattr(bot, "deletions")
b.send_message.return_value = NS(message_id=555)

def no_delete(label):
    assert not b.delete_message.called and not b.delete_messages.called, label + ": delete called"

msg = NS(from_user=NS(id=bot.DOC_ID, is_bot=False), chat=NS(id=bot.CHAT_ID), message_id=10,
         message_thread_id=bot.QUERY_TOPIC, text="/forward", reply_to_message=None)
for command in (bot.forward_for_member, bot.send_saved_now):
    b.reset_mock()
    command(msg)
    b.delete_message.assert_called_once_with(bot.CHAT_ID, 10)  # the typed command only
    assert not b.delete_messages.called
b.reset_mock()
other = NS(**dict(vars(msg), from_user=NS(id=7, is_bot=False)))
bot.forward_for_member(other)
bot.send_saved_now(other)
no_delete("someone else's /forward or /now")
bot.doc_note(msg, "x")
no_delete("doc_note")
assert bot.expiries == []

bot.send_note(msg, "quota over")
assert bot.expiries == []
no_delete("quota note")

bot.send_note(msg, "offer", lifetime=bot.OFFER_LIFETIME, markup=Markup())
assert len(bot.expiries) == 1
bot.offers[555] = {"user_id": 1}
bot.expiries[:] = [(0, 555)]
class Stop(Exception): pass
def fake_sleep(s): raise Stop()
time.sleep = fake_sleep
bot.remind_doc = lambda *a: None
bot.report_leavers = lambda *a: None
try: bot.housekeeping()
except Stop: pass
no_delete("housekeeping expiry")
b.edit_message_reply_markup.assert_called_once()
assert 555 not in bot.offers and bot.expiries == []

b.reset_mock()
bot.offers[555] = {"user_id": 7, "username": "u", "text": "t", "target": time.time(), "asked": "a"}
bot.handle_offer_choice(NS(id="c", data="qskip", from_user=NS(id=7), message=NS(message_id=555)))
no_delete("qskip")
assert b.edit_message_text.called
print("OK no deletes")
'''
def test_no_deletes():
    with tempfile.TemporaryDirectory() as d:
        env = dict(os.environ, BOT_TOKEN=FAKE, PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-I", "-c", CHILD, REPO], cwd=d, env=env, capture_output=True, text=True)
        assert r.returncode == 0 and "OK no deletes" in r.stdout, r.stdout + r.stderr
if __name__ == "__main__":
    test_no_deletes(); print("passed")
