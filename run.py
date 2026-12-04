"""Runs a bot from this folder on a server by long polling (no website or webhook needed).

The folder holds bot.py (with on_message, on_callback, background_jobs, call), token.txt and state.json.
systemd restarts this script if it stops, see amatemea-bot.service.
"""
import json
import pathlib
import sys
import time
import traceback
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import bot  # noqa: E402  (reads token.txt and state.json from this folder)

OFFSET_FILE = HERE / "offset.txt"
JOBS_EVERY_SEC = 60


def get_updates(offset):
    query = urllib.parse.urlencode({"offset": offset, "timeout": 50,
                                    "allowed_updates": json.dumps(["message", "callback_query"])})
    with urllib.request.urlopen(bot.API + "getUpdates?" + query, timeout=70) as r:
        return json.loads(r.read())["result"]


def handle(update):
    if "message" in update:
        bot.on_message(update["message"])
    elif "callback_query" in update:
        bot.on_callback(update["callback_query"])


def main():
    bot.call("deleteWebhook")  # updates now come here, not to the old website
    offset = int(OFFSET_FILE.read_text()) if OFFSET_FILE.exists() else 0
    last_jobs = 0.0
    print("bot started", flush=True)
    while True:
        try:
            for update in get_updates(offset):
                offset = update["update_id"] + 1
                try:
                    handle(update)
                except Exception:
                    traceback.print_exc()
                OFFSET_FILE.write_text(str(offset))
        except Exception as e:  # network trouble: wait a little and ask again
            print("getUpdates error", repr(e), flush=True)
            time.sleep(3)
        if time.time() - last_jobs > JOBS_EVERY_SEC:
            last_jobs = time.time()
            try:
                bot.background_jobs()
            except Exception:
                traceback.print_exc()


if __name__ == "__main__":
    main()
