"""29 Nov: the bot token must never reach a log line or a traceback. Made-up token, libraries stubbed."""
import os, subprocess, sys, tempfile
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = "123456789:" + "A" * 35
CHILD = r'''
import sys, threading, logging
from unittest.mock import MagicMock
sys.path.insert(0, sys.argv[1])
tok = sys.argv[2]
err = "Max retries exceeded with url: /bot" + tok + "/sendMessage"
sys.modules.update(telebot=MagicMock(), pytz=MagicMock())
import bot
def down(*a, **k): raise ConnectionError(err)
print(f"ERROR: {err}")
logging.getLogger("x").error(err)
t = threading.Thread(target=down); t.start(); t.join()
down()
'''
with tempfile.TemporaryDirectory() as tmp:
    r = subprocess.run([sys.executable, "-I", "-c", CHILD, REPO, FAKE], env=dict(os.environ, BOT_TOKEN=FAKE, DATA_DIR=tmp, JOINS_KEY=""),
                       cwd=tmp, capture_output=True, text=True, timeout=60)
out = r.stdout + r.stderr
assert FAKE not in out and "A" * 35 not in out, "token printed"
assert "bot<token>" in r.stdout, out[-2000:]
assert r.returncode == 1 and "Exception in thread" in r.stderr and r.stderr.count("bot<token>") >= 3, out[-2000:]
print("hide token test passed")
