"""Demo bot for Анастасия Мирославская, pilates studio on Селезнёва (Краснодар), t.me/pilateskrasnodar.

Today: «Запись @miroslavskaya_live», an auto-reply asks «персонально или группа / удобное время»,
then the admin answers by hand. Schedule lives in a Mobifitness widget.
The bot:
  - new-client offer: reformer + mat micro-group for 1300 instead of 1900, pick day and time, leave phone
  - formats and prices (abonement from 4800, individual 2700), schedule button to Mobifitness
  - personal training: pick day and hour 10–21, the admin confirms
  - question to the admin; everyone who wrote lands in the base, broadcast from the bot
  - follow-up to those who looked at the offer and did not book
Owner (/admin <code> or the demo button): requests, stats, broadcast.
"""
import datetime as dt
import json
import pathlib
import re
import secrets
import time
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).parent
TOKEN = (HERE / "token.txt").read_text(encoding="utf-8").strip()
API = f"https://api.telegram.org/bot{TOKEN}/"
STATE_FILE = HERE / "state.json"
CODE_FILE = HERE / "admin_code.txt"
MSK = dt.timezone(dt.timedelta(hours=3))
FOLLOWUP_AFTER_SEC = 120  # demo pacing; in real life a few hours
SCHEDULE_URL = ("https://mobifitness.ru/schedule-widget/?vk&code=837834&type=schedule&host=mobifitness.ru"
                "&version=v6&club=9272&language=#/schedule")
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
TIMES = {"m": "утро, 10–13", "d": "день, 13–17", "e": "вечер, 17–21"}
PAY_INFO = "Т-Банк, карта 2200 3220 4350 5572, получатель Анастасия М."

if not CODE_FILE.exists():
    CODE_FILE.write_text(secrets.token_hex(3), encoding="utf-8")
ADMIN_CODE = CODE_FILE.read_text(encoding="utf-8").strip()


def default_state():
    return {"admins": [], "clients": {}, "pending": {}, "requests": [], "questions": [], "leads": {}}


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return default_state()


state = load_state()
pending = state.setdefault("pending", {})
awaiting = state.setdefault("await", {})  # uid -> request index waiting for a receipt


def save():
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def call(method, **params):
    data = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in params.items()}
    req = urllib.request.Request(API + method, data=urllib.parse.urlencode(data).encode())
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read())
    except Exception as e:
        print("API error", method, e, flush=True)
        return {"ok": False}


def button(text, data):
    return {"text": text, "url": data} if data.startswith("http") else {"text": text, "callback_data": data}


def send(chat_id, text, buttons=None, keyboard=None, rows=None):
    params = {"chat_id": chat_id, "text": text}
    if rows:
        params["reply_markup"] = {"inline_keyboard": [[button(t, d) for t, d in row] for row in rows]}
    elif buttons:
        params["reply_markup"] = {"inline_keyboard": [[button(t, d)] for t, d in buttons]}
    elif keyboard:
        params["reply_markup"] = {"keyboard": keyboard, "resize_keyboard": True, "one_time_keyboard": keyboard is PHONE_KB}
    call("sendMessage", **params)


def drop_buttons(cb):
    m = cb["message"]
    call("editMessageReplyMarkup", chat_id=m["chat"]["id"], message_id=m["message_id"], reply_markup={"inline_keyboard": []})


def now():
    return dt.datetime.now(MSK)


def ru_day(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]} ({WEEKDAYS[d.weekday()]})"


def next_days(n=6):
    today = now().date()
    return [(today + dt.timedelta(days=i)).isoformat() for i in range(1, n + 1)]


def who(user):
    name = user.get("first_name", "") or "Без имени"
    return f"{name} (@{user['username']})" if user.get("username") else name


def notify_admins(text):
    for a in state["admins"]:
        send(a, text, keyboard=ADMIN_KB)


def remember(chat_id, user):
    if chat_id not in state["admins"]:
        state["clients"].setdefault(str(chat_id), who(user))


MENU = [("🎁 Первый визит за 1300 ₽ вместо 1900", "menu:trial"), ("🧘‍♀️ Форматы и цены", "menu:prices"),
        ("📅 Расписание онлайн", SCHEDULE_URL), ("👤 Персональная тренировка", "menu:personal"),
        ("💬 Задать вопрос", "menu:ask"), ("👑 Как это видит студия (демо)", "menu:owner")]
ADMIN_KB = [[{"text": "📋 Заявки"}, {"text": "📊 Статистика"}], [{"text": "📣 Рассылка по базе"}, {"text": "↩️ Выйти из кабинета"}]]
PHONE_KB = [[{"text": "📱 Отправить мой номер", "request_contact": True}]]


def greet(chat_id):
    send(chat_id, "Привет 🤍\nЭто студия пилатеса и йоги на Селезнёва, Краснодар\n\n"
                  "Реформеры, коврики, растяжка. Мини-группы до 6 человек и персональные тренировки.\n\n"
                  "Здесь можно сразу записаться, посмотреть цены и расписание или задать вопрос 👇", buttons=MENU)


def show_trial(chat_id, user):
    state["leads"].setdefault(str(chat_id), {"name": who(user), "ts": time.time(), "followed": False, "bought": False})
    send(chat_id, "🎁 Предложение для тех, кто у нас впервые\n\n"
                  "1 тренировка на реформере (большое оборудование)\n"
                  "+ 1 тренировка на ковриках в мини-группе\n\n"
                  "всего 1300 ₽ вместо 1900 ₽\n\n"
                  "Выберите день, когда удобно прийти в первый раз 👇",
         rows=[[(ru_day(d), f"tday:{d}") for d in next_days()[i:i + 2]] for i in range(0, 6, 2)])


def show_prices(chat_id):
    send(chat_id, "🧘‍♀️ Форматы и цены\n\n"
                  "• Пилатес на реформере, мини-группа до 6 человек\n"
                  "• Пилатес на ковриках, йога, растяжка, мини-группы\n"
                  "• Персональная тренировка, 2700 ₽ разово\n"
                  "• Абонементы на групповые от 4800 ₽\n\n"
                  "🎁 Первый визит, реформер + коврики, 1300 ₽ вместо 1900 ₽",
         buttons=[MENU[0], MENU[2], MENU[3]])


def show_personal(chat_id, user):
    state["leads"].setdefault(str(chat_id), {"name": who(user), "ts": time.time(), "followed": False, "bought": False})
    send(chat_id, "👤 Персональная тренировка, 2700 ₽\n\n"
                  "Тренер занимается только с вами, на реформере или на ковриках. "
                  "Подходит, если есть боли в спине, восстановление или хочется быстрее результат.\n\n"
                  "Выберите день 👇",
         rows=[[(ru_day(d), f"pday:{d}") for d in next_days()[i:i + 2]] for i in range(0, 6, 2)])


def admin_requests(chat_id):
    reqs = state["requests"][-10:]
    lines = [f"• {r['kind']} · {r['when']}" + (f" · {r['status']}" if r.get("status") else "") +
             f"\n   {r['name']} · {r.get('phone', '-')}" for r in reqs]
    parts = ["📋 Заявки\n" + ("\n".join(lines) or "пока нет, запишитесь сами как клиент и посмотрите, что придёт сюда")]
    if state["questions"]:
        parts.append("💬 Вопросы\n" + "\n".join(f"• {q['name']}: {q['text']}" for q in state["questions"][-5:]))
    send(chat_id, "\n\n".join(parts), keyboard=ADMIN_KB)


def admin_stats(chat_id):
    trial = sum(1 for r in state["requests"] if r["kind"].startswith("Первый"))
    pers = sum(1 for r in state["requests"] if r["kind"].startswith("Персональн"))
    looked = len(state["leads"])
    send(chat_id, f"📊 Статистика\n\n👭 людей в базе бота: {len(state['clients'])}\n"
                  f"👀 смотрели запись: {looked}\n"
                  f"🎁 записались на первый визит: {trial}\n"
                  f"👤 заявок на персональные: {pers}\n"
                  f"💬 вопросов: {len(state['questions'])}", keyboard=ADMIN_KB)


def finish_request(chat_id, user, st, phone):
    kind, amount = ("Первый визит", 1300) if st["kind"] == "trial" else ("Персональная", 2700)
    when = f"{ru_day(st['day'])}, {st['time']}"
    rid = len(state["requests"])
    state["requests"].append({"kind": f"{kind} {amount} ₽", "when": when, "name": who(user), "phone": phone,
                              "uid": str(chat_id), "status": "ждёт оплату"})
    awaiting[str(chat_id)] = rid
    call("sendMessage", chat_id=chat_id, text="Спасибо 🤍", reply_markup={"remove_keyboard": True})
    send(chat_id, f"Место за вами держим 2 часа 🤍\n\n{kind}\n📅 {when}\n📍 Краснодар, ул. Селезнёва\n\n"
                  f"💳 Чтобы закрепить запись, переведите {amount} ₽\n{PAY_INFO}\n\n"
                  "После перевода пришлите сюда скриншот чека 📎, и запись подтвердится",
         buttons=[("✅ Я оплатила", "paid:")])
    notify_admins(f"🔔 Новая запись, ждёт оплату\n{kind} {amount} ₽\n📅 {when}\n👤 {who(user)}\n📱 {phone}\n\n"
                  "когда клиент пришлёт чек, он появится здесь")


def ask_receipt(chat_id):
    send(chat_id, f"Пришлите, пожалуйста, скриншот или фото чека 📎\nбез него администратор не увидит, что оплата ваша\n\n{PAY_INFO}")


def take_receipt(chat_id, msg):
    uid = str(chat_id)
    photo = (msg.get("photo") or [{}])[-1].get("file_id")
    doc = (msg.get("document") or {}).get("file_id")
    rid = awaiting.pop(uid)
    r = state["requests"][rid]
    r["status"] = "чек на проверке"
    cap = f"🧾 Чек по записи\n{r['kind']}\n📅 {r['when']}\n👤 {r['name']}\n📱 {r['phone']}\n\nпроверьте поступление в банке"
    kb = {"inline_keyboard": [[button("✅ Оплата пришла", f"payok:{rid}"), button("❌ Не вижу оплату", f"payno:{rid}")]]}
    for a in state["admins"]:
        if photo:
            call("sendPhoto", chat_id=a, photo=photo, caption=cap, reply_markup=kb)
        else:
            call("sendDocument", chat_id=a, document=doc, caption=cap, reply_markup=kb)
    send(chat_id, "Чек у администратора 🤍\nкак только оплата подтвердится, напишу вам здесь")


def on_message(msg):
    try:
        _on_message(msg)
    finally:
        save()


def _on_message(msg):
    chat_id = msg["chat"]["id"]
    uid = str(chat_id)
    text = (msg.get("text") or "").strip()
    user = msg.get("from", {})
    is_admin = chat_id in state["admins"]

    if text.startswith("/admin"):
        if is_admin or text.split()[-1] == ADMIN_CODE:
            if not is_admin:
                state["admins"].append(chat_id)
                state["clients"].pop(uid, None)
            send(chat_id, "Это кабинет студии 👑\nсюда приходят заявки и вопросы", keyboard=ADMIN_KB)
        else:
            greet(chat_id)
        return
    if text == "/cancel":
        pending.pop(uid, None)
        call("sendMessage", chat_id=chat_id, text="Отменила", reply_markup={"remove_keyboard": True})
        return
    if text.startswith("/start"):
        pending.pop(uid, None)
    if is_admin:
        if text == "📋 Заявки":
            pending.pop(uid, None)
            return admin_requests(chat_id)
        if text == "📊 Статистика":
            pending.pop(uid, None)
            return admin_stats(chat_id)
        if text == "↩️ Выйти из кабинета":
            pending.pop(uid, None)  # stays an admin, so notices and receipts still reach this chat
            call("sendMessage", chat_id=chat_id, text="Вышли из кабинета, уведомления и чеки будут приходить сюда же. "
                                                     "Вернуться: /admin", reply_markup={"remove_keyboard": True})
            return greet(chat_id)
        if text == "📣 Рассылка по базе":
            pending[uid] = {"step": "broadcast"}
            send(chat_id, f"Напишите текст, отправлю его всем, кто есть в базе бота ({len(state['clients'])})\n\n(отмена /cancel)")
            return

    st = pending.get(uid)
    if uid in awaiting and (msg.get("photo") or msg.get("document")):
        return take_receipt(chat_id, msg)
    if uid in awaiting and not st and text and not text.startswith("/"):
        return ask_receipt(chat_id)
    if st and st.get("step") == "broadcast":
        if not text:
            send(chat_id, "Пока умею рассылать только текст")
            return
        del pending[uid]
        for c in state["clients"]:
            send(int(c), text, buttons=[MENU[0]])
        send(chat_id, f"Отправила {len(state['clients'])} людям ✅", keyboard=ADMIN_KB)
        return
    if st and st.get("step") == "phone":
        phone = (msg.get("contact") or {}).get("phone_number") or text
        if len(re.sub(r"\D", "", phone)) < 10:
            send(chat_id, "Нажмите кнопку ниже или напишите номер цифрами 🙂", keyboard=PHONE_KB)
            return
        del pending[uid]
        return finish_request(chat_id, user, st, phone)
    if st and st.get("step") == "ask":
        if not text:
            send(chat_id, "Напишите вопрос текстом, пожалуйста")
            return
        del pending[uid]
        state["questions"].append({"name": who(user), "text": text})
        notify_admins(f"💬 Вопрос от {who(user)}\n\n{text}")
        send(chat_id, "Передала администратору, ответим вам здесь в ближайшее время 🤍")
        return

    remember(chat_id, user)
    word = re.sub(r"[^А-ЯЁA-Z]", "", (text.split(" ", 1)[1] if text.startswith("/start ") else text).upper())
    if word in ("ПРОБНОЕ", "ПЕРВЫЙ", "АКЦИЯ", "TRIAL"):
        return show_trial(chat_id, user)
    if word in ("ЦЕНЫ", "ЦЕНА", "АБОНЕМЕНТ"):
        return show_prices(chat_id)
    greet(chat_id)


def ask_time(chat_id, kind, day):
    send(chat_id, f"{ru_day(day)}, в какое время удобнее?",
         buttons=[(label, f"{kind}time:{day}|{key}") for key, label in TIMES.items()])


def on_callback(cb):
    call("answerCallbackQuery", callback_query_id=cb["id"])
    chat_id = cb["message"]["chat"]["id"]
    uid = str(chat_id)
    user = cb["from"]
    kind, _, arg = cb["data"].partition(":")
    remember(chat_id, user)

    if kind == "menu":
        if arg == "trial":
            show_trial(chat_id, user)
        elif arg == "prices":
            show_prices(chat_id)
        elif arg == "personal":
            show_personal(chat_id, user)
        elif arg == "ask":
            pending[uid] = {"step": "ask"}
            send(chat_id, "Напишите ваш вопрос, передам администратору 🤍")
        elif arg == "owner":
            if chat_id not in state["admins"]:
                state["admins"].append(chat_id)
                state["clients"].pop(uid, None)
            send(chat_id, "Это кабинет студии 👑\nсюда приходят заявки и вопросы\n\n"
                          "попробуйте: выйдите из кабинета, запишитесь как клиент, и сюда придёт уведомление",
                 keyboard=ADMIN_KB)
    elif kind == "paid":
        if uid in awaiting:
            ask_receipt(chat_id)
        else:
            send(chat_id, "Эта запись уже оплачена или отменена 🤍", buttons=[MENU[0], MENU[1]])
    elif kind in ("payok", "payno"):
        if chat_id not in state["admins"]:
            return greet(chat_id)
        drop_buttons(cb)
        rid = int(arg)
        r = state["requests"][rid]
        if kind == "payok":
            r["status"] = "оплачено"
            lead = state["leads"].get(r["uid"])
            if lead:
                lead["bought"] = True
            send(int(r["uid"]), f"Оплата получена, вы записаны ✅\n\n{r['kind']}\n📅 {r['when']}\n📍 Краснодар, ул. Селезнёва\n\n"
                                "Возьмите удобную одежду и носочки 🧦")
            send(chat_id, f"Отметила оплаченным ✅ клиенту написала\n{r['kind']} · {r['when']}", keyboard=ADMIN_KB)
        else:
            r["status"] = "ждёт оплату"
            awaiting[r["uid"]] = rid
            send(int(r["uid"]), f"Администратор пока не видит оплату 🙏\n\n{PAY_INFO}\n\nпроверьте перевод и пришлите чек ещё раз")
            send(chat_id, "Написала клиенту, что оплаты пока нет", keyboard=ADMIN_KB)
    elif kind in ("tday", "pday"):
        drop_buttons(cb)
        ask_time(chat_id, kind[0], arg)
    elif kind in ("ttime", "ptime"):
        drop_buttons(cb)
        day, _, key = arg.partition("|")
        pending[uid] = {"step": "phone", "kind": "trial" if kind == "ttime" else "personal",
                        "day": day, "time": TIMES.get(key, key)}
        send(chat_id, f"Отлично, {ru_day(day)}, {TIMES.get(key, key)} 🤍\n\n"
                      "Оставьте номер телефона, чтобы администратор подтвердил время",
             keyboard=PHONE_KB)
    save()


def background_jobs():
    changed = False
    t = time.time()
    for uid, lead in state["leads"].items():
        if lead.get("bought") or lead["followed"] or t - lead["ts"] < FOLLOWUP_AFTER_SEC:
            continue
        lead["followed"] = changed = True
        send(int(uid), "Вы смотрели запись на первый визит 🤍\n\n"
                       "Напомню, реформер + коврики сейчас 1300 ₽ вместо 1900 ₽. "
                       "Если есть вопросы, напишите, ответим",
             buttons=[MENU[0], ("💬 Задать вопрос", "menu:ask")])
    if changed:
        save()


def main():
    print("Bot running | owner code:", ADMIN_CODE, flush=True)
    offset = 0
    while True:
        res = call("getUpdates", offset=offset, timeout=20)
        for upd in res.get("result", []):
            offset = upd["update_id"] + 1
            try:
                if "message" in upd:
                    on_message(upd["message"])
                elif "callback_query" in upd:
                    on_callback(upd["callback_query"])
            except Exception as e:
                print("handler error", repr(e), flush=True)
        background_jobs()
        if not res.get("ok"):
            time.sleep(3)


if __name__ == "__main__":
    main()
