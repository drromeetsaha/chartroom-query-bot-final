"""Monthly quota tests. Libraries stubbed, dummy token."""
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


from datetime import datetime, timezone, timedelta, tzinfo
from types import SimpleNamespace as NS
from concurrent.futures import ThreadPoolExecutor
class India(tzinfo):
    def utcoffset(self, dt): return timedelta(hours=5, minutes=30)
    def dst(self, dt): return timedelta(0)
    def localize(self, dt): return dt.replace(tzinfo=self)
bot.IST = India()
bot.get_current_ist = lambda: now
now = datetime(2026,12,21,10,tzinfo=bot.IST)
bot.forward_query = MagicMock()
def ask(mid, uid=1):
    bot.handle_query(NS(message_id=mid, from_user=NS(id=uid,username='example'),text='#query test'))
def count(uid, month='2026-12'):
    return len(bot.charges(uid,month))
with ThreadPoolExecutor(4) as pool:
    list(pool.map(ask,[1,1]))
    assert count(1)==bot.forward_query.call_count==1
    ask(2)
    list(pool.map(ask,[3,4]))
assert count(1)==bot.forward_query.call_count==3
assert '0 left' in bot.bot.send_message.call_args.args[1]
ask(5,2)
assert count(2)==1
now = datetime(2026,12,31,23,59,tzinfo=bot.IST)
bot.bot.send_message.return_value = NS(message_id=90)
ask(6)
call = NS(message=NS(message_id=90),from_user=NS(id=1),data='qsave',id='a')
bot.handle_offer_choice(call)
bot.handle_offer_choice(call)
jan='2027-01'
assert len(bot.db['saved'])==count(1,jan)==1 and count(1)==3
assert bot.month_of(now.astimezone(timezone.utc))=='2026-12'
now += timedelta(minutes=1)
assert bot.month_of(now.astimezone(timezone.utc))==jan
now += timedelta(days=3)
ask(7)
ask(8)
ask(9)
assert count(1,jan)==3 and bot.forward_query.call_count==6
bot.db['user_queries']['3']=dict(week_start='2026-12-21',week_count=1)
assert count(3)==1
bot.db['user_queries']['4']=dict(week_start='2026-12-28',week_count=1)
bot.db['saved'].append(dict(user_id=4,target=datetime(2027,1,1,tzinfo=bot.IST).timestamp()))
assert count(4)==0 and count(4,jan)==1
bot.db['user_queries']['5']=dict(week_start='2026-12-21',week_count=1)
bot.db['saved'].append(dict(user_id=5,target=datetime(2026,12,18,tzinfo=bot.IST).timestamp()))
assert count(5)==2
bot.save_db()
bot.db=bot.load_db()
assert count(4,jan)==1 and count(1)==3
print("monthly quota test passed")
'''
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, REPO], env=dict(os.environ, BOT_TOKEN=FAKE, DATA_DIR=tmp, JOINS_KEY=""),
                       cwd=tmp, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "monthly quota test passed" in r.stdout, (r.stdout + r.stderr)[-4000:]
print("monthly quota test passed")
