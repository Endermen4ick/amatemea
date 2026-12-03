"""Webhook host for several demo bots on one PythonAnywhere free web app.

Each bot lives in its own folder (bot.py, token.txt, hook_secret.txt, state.json) and gets its own
URL: POST /hook/<secret> for the first bot here, /b/<name>/<secret> for the others.

The free plan sends outgoing HTTP through a proxy that sometimes answers 503. So while an update is
handled, API calls are collected; one call for the chat that wrote (its first message, or else the
first button edit) is returned in the webhook response itself, which Telegram executes without our
proxy. The rest go out normally with retries.
"""
import importlib.util
import json
import pathlib
import threading
import time
import traceback

from flask import Flask, Response, abort, request

HOME = pathlib.Path(__file__).parent
app = Flask(__name__)
_ctx = threading.local()


def load(name, folder):
    spec = importlib.util.spec_from_file_location(name, folder / "bot.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Hosted:
    def __init__(self, mod, folder):
        self.mod = mod
        self.secret = (folder / "hook_secret.txt").read_text(encoding="utf-8").strip()
        self.lock = threading.RLock()
        self.timer = None
        self.http_call = mod.call
        mod.call = self.routed_call

    def http_with_retry(self, method, **params):
        tries = 1 if method == "answerCallbackQuery" else 3
        for attempt in range(tries):
            res = self.http_call(method, **params)
            if res.get("ok"):
                return res
            if attempt < tries - 1:
                time.sleep(1 + attempt)
        return res

    def routed_call(self, method, **params):
        buf = getattr(_ctx, "buf", None)
        if buf is not None and getattr(_ctx, "host", None) is self:
            buf.append((method, params))
            return {"ok": True, "result": {}}
        return self.http_with_retry(method, **params)

    def run_jobs(self):
        with self.lock:
            try:
                self.mod.background_jobs()
            except Exception:
                traceback.print_exc()

    def followups_waiting(self):
        st = self.mod.state
        if "events" in st:
            return any(uid not in ev["paid"] and not lead["followed"]
                       for ev in st["events"] for uid, lead in ev["leads"].items())
        return any(not lead.get("followed") and not lead.get("bought") for lead in st.get("leads", {}).values())

    def timer_fired(self):
        self.timer = None
        self.run_jobs()
        if self.followups_waiting():
            self.schedule(30)

    def schedule(self, delay=None):
        if self.timer and self.timer.is_alive():
            return
        self.timer = threading.Timer(delay or self.mod.FOLLOWUP_AFTER_SEC + 10, self.timer_fired)
        self.timer.daemon = True
        self.timer.start()

    def handle(self, secret):
        if secret != self.secret:
            abort(403)
        upd = request.get_json(force=True, silent=True) or {}
        src = upd.get("message") or (upd.get("callback_query") or {}).get("message") or {}
        chat = str((src.get("chat") or {}).get("id"))
        _ctx.host, _ctx.buf = self, []
        with self.lock:
            try:
                if "message" in upd:
                    self.mod.on_message(upd["message"])
                elif "callback_query" in upd:
                    self.mod.on_callback(upd["callback_query"])
            except Exception:
                traceback.print_exc()
        calls, _ctx.buf, _ctx.host = _ctx.buf, None, None
        mine = [i for i, (m, p) in enumerate(calls) if str(p.get("chat_id")) == chat]
        pick = next((i for i in mine if calls[i][0] == "sendMessage"),
                    next((i for i in mine if calls[i][0].startswith("edit")), None))
        for i, (m, p) in enumerate(calls):
            if i != pick:
                self.http_with_retry(m, **p)
        self.run_jobs()
        if "message" in upd:
            self.schedule()
        if pick is None:
            return "ok"
        method, params = calls[pick]
        return Response(json.dumps(dict(params, method=method), ensure_ascii=False), mimetype="application/json")


import bot  # noqa: E402  Елена (rasstanovki_demo_bot) lives in this folder

BOTS = {"main": Hosted(bot, HOME)}
for name, folder in (("olga", HOME.parent / "olga"), ("sveta", HOME.parent / "sveta"),
                     ("pilates", HOME.parent / "pilates"), ("iphone", HOME.parent / "iphone"),
                     ("amatemea", HOME.parent / "amatemea")):
    if (folder / "token.txt").exists() and (folder / "token.txt").read_text(encoding="utf-8").strip():
        try:
            BOTS[name] = Hosted(load(f"{name}_bot", folder), folder)
        except Exception:
            traceback.print_exc()


@app.route("/")
def index():
    return "ok " + ",".join(BOTS)


@app.route("/hook/<secret>", methods=["POST"])
def hook(secret):
    return BOTS["main"].handle(secret)


@app.route("/b/<name>/<secret>", methods=["POST"])
def hook_named(name, secret):
    if name not in BOTS:
        abort(404)
    return BOTS[name].handle(secret)


@app.route("/setup/<name>/<secret>")
def setup(name, secret):
    """Point the bot's webhook at this app; the token never leaves the server."""
    h = BOTS.get(name)
    if not h or secret != h.secret:
        abort(403)
    url = request.host_url.replace("http://", "https://") + f"b/{name}/{h.secret}"
    res = h.http_with_retry("setWebhook", url=url, drop_pending_updates=True)
    return {"ok": res.get("ok"), "description": res.get("description")}


@app.route("/tick/<secret>")
def tick(secret):
    hosts = [h for h in BOTS.values() if h.secret == secret]
    if not hosts:
        abort(403)
    for h in hosts:
        h.run_jobs()
    return "ok"
