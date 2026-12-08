"""8 Dec: /start and /stats answer only in the ChartRoom group and Doc's private chat. Libraries stubbed, dummy token."""
import os, subprocess, sys, tempfile
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = "123456789:" + "A" * 35
CHILD = r'''
import sys
from unittest.mock import MagicMock
sys.path.insert(0, sys.argv[1])
telebot = MagicMock()
filters = {}
def handler(*a, **k):
    def keep(f):
        filters[f.__name__] = k.get("func")
        return f
    return keep
telebot.TeleBot.return_value.message_handler.side_effect = handler
for kind in ("callback_query_handler", "chat_member_handler"):
    getattr(telebot.TeleBot.return_value, kind).side_effect = lambda *a, **k: (lambda f: f)
sys.modules.update(telebot=telebot, pytz=MagicMock())
import bot

def msg(chat_id):
    m = MagicMock(); m.chat.id = chat_id
    return m

for name in ("start", "stats"):
    allowed = filters[name]
    assert allowed(msg(bot.CHAT_ID)) and allowed(msg(bot.DOC_ID)), name
    assert not allowed(msg(111)) and not allowed(msg(-1001111111111)), name
print("start/stats test passed")
'''
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, REPO], env=dict(os.environ, BOT_TOKEN=FAKE, DATA_DIR=tmp, JOINS_KEY=""),
                       cwd=tmp, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "start/stats test passed" in r.stdout, (r.stdout + r.stderr)[-4000:]
print("start/stats test passed")
