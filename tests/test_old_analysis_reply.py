"""20 Dec 2026: Doc replies to his OLD plain-text view ("as per our last analysis") and the member's query is found by the stock
named anywhere in that old post, not only by a "#Tag" in its first line. Libraries stubbed, dummy token."""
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
bot.IST = timezone(timedelta(hours=5, minutes=30))   # pytz is stubbed here
now = time.time()
def entry(name, text, uid, ago=3600):
    return {"user_id": uid, "name": name, "ts": now - ago, "tags": bot.stock_tags(text), "stocks": [s.upper() for s in bot.find_stocks(text)], "text": text}
bot.db["forwarded"] = {"1": entry("@krish_001", "MCX", 1), "2": entry("Mohammad", "QUICKHEAL", 2), "3": entry("@Lamearust", "reliance", 3),
                       "4": entry("Other", "MCX view please", 4), "5": entry("Old", "MCX", 5, ago=9 * 86400)}
def msg(text, old=None):
    return NS(message_id=777, text=text, caption=None, entities=None, caption_entities=None, reply_to_message=(NS(text=old, caption=None, message_id=999999) if old is not None else None))
old_view = "MCX might be doing a Cup n Handle breakout. It might extend to 4k also. But weekly can started forming..."
# 1. plain-text old view, no #tag anywhere: both open MCX queries (not the 9-day-old one) are found
assert sorted(bot.open_query_for([msg("As per our last analysis we had said that a cup and handle breakout might extend", old_view)])) == ["1", "4"]
# 2. Doc names the stock himself in the first line
assert bot.open_query_for([msg("#Quickheal Mohammad as per last analysis")]) == ["2"]
assert bot.open_query_for([msg("Quickheal as per last analysis, support 234 to 267")]) == ["2"]
# 3. the member's name wins over the stock
assert bot.open_query_for([msg("@krish_001 as per last analysis", old_view)]) == ["1"]
# 4. an old post about something else matches nothing; no old post and no name matches nothing
assert bot.open_query_for([msg("As per our last analysis", "TCS looks weak here")]) == []
assert bot.open_query_for([msg("As per our last analysis")]) == []
# 5. the 3:30 PM check: the old post's stock counts as named
bot.db["doc_heads"] = []
bot.answer_done([msg("As per our last analysis we had said", old_view)])
assert bot.answered(bot.db["forwarded"]["4"]), bot.db["doc_heads"]
assert not bot.answered(bot.db["forwarded"]["3"])
# 6. private summary: Doc's earlier answer on a stock is remembered and offered when the stock is asked again
assert "MCX" in bot.db["doc_views"] or "mcx" in bot.db["doc_views"], bot.db.get("doc_views")
note = bot.doc_summary("@newbie", "mcx view please")
assert "you last answered here" in note and "t.me/c/" in note and "MCX" in note, note
assert bot.doc_summary("@newbie", "reliance view") == ""
# 7. 23 Dec: an editorial hashtag, a lower-case ticker in the old post, and a stock on the second line are all found
def fresh():
    bot.db["forwarded"] = {"1": entry("@krish_001", "MCX", 1, ago=5 * 86400), "3": entry("@Lamearust", "reliance", 3), "6": entry("@bz", "BOTZ", 6)}
fresh()
assert bot.open_query_for([msg("#Update", "view on mcx")]) == ["1"]
assert bot.open_query_for([msg("Hold", "view on botz from here")]) == ["6"]
assert bot.open_query_for([msg("Hold\nMCX still fine")]) == ["1"]
assert bot.open_query_for([msg("Hold\nMCX and reliance both fine")]) == []          # two stocks in passing: no guess
assert bot.open_query_for([msg("#Reliance @krish_001 update")]) == ["1"]             # the member named: their query
# 8. a bare-chart query gets the stock from Doc's answer; a failed send leaves it to be tagged again
sent = []
def ok(chat, text, **k):
    sent.append(text)
def down(*a, **k):
    raise OSError("down")
bot.time.sleep = lambda s: None
bot.db["forwarded"] = {"9": dict(entry("@pic", "x", 9), tags="", stocks=[])}
bot.bot.send_message = down
bot.tag_member("9", [msg("MCX looks good above resistance")])
assert not bot.db["forwarded"]["9"]["tagged"]
bot.bot.send_message = ok
bot.tag_member("9", [msg("MCX looks good above resistance")])
assert bot.db["forwarded"]["9"]["tagged"] and sent and sent[0].startswith("#Mcx "), sent
bot.db["forwarded"] = {"9": dict(entry("@pic", "x", 9), tags="", stocks=[])}; sent.clear()
bot.tag_member("9", [msg("Looks fine", "earlier view on TATASTEEL, support 120")])
assert sent[0].startswith("#Tatasteel "), sent
print("old analysis reply test passed")
'''
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, REPO], env=dict(os.environ, BOT_TOKEN=FAKE, DATA_DIR=tmp, JOINS_KEY=""),
                       cwd=tmp, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "old analysis reply test passed" in r.stdout, (r.stdout + r.stderr)[-4000:]
print("old analysis reply test passed")
