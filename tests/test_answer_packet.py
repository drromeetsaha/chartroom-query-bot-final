"""20 Dec 2026: Doc's private answer packet when a query is forwarded: query text, his last answer (date, first line, link), chart
query link, earlier open query of the same member. Private to DOC_ID only; a failure never blocks the forward.
Libraries stubbed, dummy token."""
import os, subprocess, sys, tempfile
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = "123456789:" + "A" * 35
CHILD = r'''
import sys, time
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
sys.path.insert(0, sys.argv[1])
telebot = MagicMock()
for kind in ("message_handler", "callback_query_handler", "chat_member_handler"):
    getattr(telebot.TeleBot.return_value, kind).side_effect = lambda *a, **k: (lambda f: f)
sys.modules.update(telebot=telebot, pytz=MagicMock())
import bot
bot.save_db = lambda: None
from datetime import timezone, timedelta
bot.IST = timezone(timedelta(hours=5, minutes=30))
now = time.time()
long_q = "mcx view please " + "x" * 300
bot.db["doc_views"] = {"mcx": {"ts": now - 86400, "id": 4242, "head": "MCX cup and handle breakout may extend to 4k " + "y" * 50}}
bot.db["forwarded"] = {"10": {"user_id": 7, "name": "@a", "ts": now - 86400, "tags": [], "stocks": ["MCX"], "text": "MCX earlier"},
                       "11": {"user_id": 7, "name": "@a", "ts": now - 86400, "tags": [], "stocks": ["MCX"], "text": "tagged one", "tagged": True},
                       "12": {"user_id": 8, "name": "@b", "ts": now - 3600, "tags": [], "stocks": ["MCX"], "text": "other member"}}
# 1. contents
n = bot.doc_summary("@a", long_q, user_id=7, query_link="https://t.me/c/1/99")
assert "mcx view please" in n and "x" * 150 in n and "x" * 250 not in n, n   # 200 chars of the query
assert "you last answered here" in n and '"MCX cup and handle breakout may extend to 4k' in n and "y" * 40 not in n, n  # head cut at 60
assert "/4242" in n and "Chart query: https://t.me/c/1/99" in n, n
assert "earlier open query on MCX: MCX earlier" in n and "tagged one" not in n and "other member" not in n, n
# open query older than 3 days is not mentioned
bot.db["forwarded"]["10"]["ts"] = now - 4 * 86400
assert "earlier open query" not in bot.doc_summary("@a", "mcx", user_id=7)
bot.db["forwarded"]["10"]["ts"] = now - 3600
# 2. never answered: no packet
assert bot.doc_summary("@a", "reliance view", user_id=7, query_link="x") == ""
# 3. private + 4. failure does not block forwarding
sent = NS(message_id=555)
bot.bot.send_message = MagicMock(return_value=sent); bot.bot.send_photo = MagicMock(return_value=sent)
bot.forward_query("@a", "mcx view", user_id=7, photo="FILE")
dm = [c for c in bot.bot.send_message.call_args_list if c.args[0] == bot.DOC_ID]
assert len(dm) == 1 and "Chart query:" in dm[0].args[1] and "/555" in dm[0].args[1], bot.bot.send_message.call_args_list
assert all(c.args[0] in (bot.DOC_ID,) for c in bot.bot.send_message.call_args_list), "packet must go only to Doc"
assert bot.bot.send_photo.call_args.args[0] == bot.CHAT_ID
assert "555" in bot.db["forwarded"]
def boom(chat, *a, **k):
    if chat == bot.DOC_ID: raise RuntimeError("blocked")
    return sent
bot.bot.send_message = MagicMock(side_effect=boom)
bot.forward_query("@a", "mcx view", user_id=7)      # must not raise
group = [c for c in bot.bot.send_message.call_args_list if c.args[0] == bot.CHAT_ID]
assert len(group) == 1, "query still goes to the group"
print("answer packet test passed")
'''
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, REPO], env=dict(os.environ, BOT_TOKEN=FAKE, DATA_DIR=tmp, JOINS_KEY=""),
                       cwd=tmp, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "answer packet test passed" in r.stdout, (r.stdout + r.stderr)[-4000:]
print("answer packet test passed")
