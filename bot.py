"""Demo bot for Amatemea, jewelry workshop of Alyona (t.me/amatemea, amatemea.ru, Электрозаводская 21 к41).

Today orders go through Instagram direct, WhatsApp and TG DMs; the workshop is by appointment.
The bot:
  - catalog: 10 real pieces from the channel with photos (prices are not public, the master answers)
  - order a piece: delivery choice, contact
  - custom order: type, idea, deadline, contact
  - workshop appointment: day, time, purpose, contact
  - how to get there, question to the master
  - follow-up to those who looked at the catalog and did not order
Owner (/admin <code> or the demo button): requests, stats, broadcast to everyone in the bot.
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
IMG = "https://endermen4ick.github.io/amatemea/img/"
ADDRESS = "Москва, ул. Электрозаводская, 21 к41"
MAPS = "https://yandex.ru/maps/?text=" + urllib.parse.quote("Москва Электрозаводская 21 к41")
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
TIMES = ["12:00", "14:00", "16:00", "18:30"]

ITEMS = [
    (902, "Чокер «Грибочек»", "Маленький талисман с лесной магией. Чокер из натуральных камней с грибочком"),
    (849, "Жемчужный чокер HOT", "Жемчуг разных форм и оттенков с серебряными буквами, покрытыми родием"),
    (883, "Серьги SEX & LOVE", "Две серьги, две стороны: энергия желания и нежность"),
    (845, "Серьги «Грани силы»", "Чёткие линии и дерзкий характер. Женственность бывает острой"),
    (851, "Дофаминовые кольца", "Серебро с цветной нано-керамикой, регулируемый размер"),
    (816, "Кулон «Португальский кораблик»", "Ажурное унисекс-украшение редкой формы"),
    (813, "Кулон-осьминог с жемчужиной", "Морская стихия в эстетике high fashion"),
    (814, "Моносерьга «Сколопендра»", "Пластичная, почти скульптурная форма. Сильный акцент образа"),
    (835, "Падел-коллекция", "Лимитированные украшения и брелоки в виде падел-ракеток"),
    (864, "Брелки «Теннис»", "Стразовые теннисные мячи, каждый собран вручную"),
]
ITEM = {str(i): (n, d) for i, n, d in ITEMS}
SHORT = {902: "Грибочек", 849: "Чокер HOT", 883: "SEX & LOVE", 845: "Грани силы", 851: "Кольца",
         816: "Кораблик", 813: "Осьминог", 814: "Сколопендра", 835: "Падел", 864: "Теннис"}
DELIVERY = {"pick": "Самовывоз из мастерской", "msk": "Доставка по Москве", "rf": "Доставка СДЭК по России"}
KINDS = ["Кольцо", "Серьги", "Кулон", "Чокер", "Брелок", "Подарок"]
TERMS = {"free": "Не срочно", "2w": "До 2 недель", "ny": "К Новому году"}
WHY = {"look": "Посмотреть и примерить", "take": "Забрать заказ", "talk": "Обсудить индивидуальный заказ"}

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


def markup(buttons=None, rows=None):
    if rows:
        return {"inline_keyboard": [[button(t, d) for t, d in row] for row in rows]}
    return {"inline_keyboard": [[button(t, d)] for t, d in buttons]}


def send(chat_id, text, buttons=None, keyboard=None, rows=None):
    params = {"chat_id": chat_id, "text": text}
    if rows or buttons:
        params["reply_markup"] = markup(buttons, rows)
    elif keyboard:
        params["reply_markup"] = {"keyboard": keyboard, "resize_keyboard": True, "one_time_keyboard": keyboard is PHONE_KB}
    call("sendMessage", **params)


def send_photo(chat_id, photo, caption, buttons):
    call("sendPhoto", chat_id=chat_id, photo=photo, caption=caption, reply_markup=markup(buttons))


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


MENU = [("🛍 Каталог", "menu:catalog"), ("💍 Украшение на заказ", "menu:custom"),
        ("🗓 Записаться в мастерскую", "menu:visit"), ("📍 Как добраться", "menu:where"),
        ("💬 Написать мастеру", "menu:ask"), ("👑 Как это видит мастер (демо)", "menu:owner")]
ADMIN_KB = [[{"text": "📋 Заявки"}, {"text": "📊 Статистика"}], [{"text": "📣 Рассылка по базе"}, {"text": "↩️ Выйти из кабинета"}]]
PHONE_KB = [[{"text": "📱 Отправить мой номер", "request_contact": True}]]


def greet(chat_id):
    send(chat_id, "Привет 🖤\nЭто мастерская Amatemea\n\n"
                  "Авторские украшения ручной работы для повседневной жизни и вечеринок. "
                  "Мастер может работать над одним изделием несколько дней.\n\n"
                  "Здесь можно выбрать украшение, заказать своё или записаться в мастерскую 👇", buttons=MENU)


def show_catalog(chat_id, user):
    state["leads"].setdefault(str(chat_id), {"name": who(user), "ts": time.time(), "followed": False, "bought": False})
    media = [{"type": "photo", "media": f"{IMG}{i}.jpg", "caption": f"{k + 1}. {n}\n{d}"}
             for k, (i, n, d) in enumerate(ITEMS)]
    media[0]["caption"] = "🛍 Каталог Amatemea, каждое украшение сделано вручную\n\n" + media[0]["caption"]
    call("sendMediaGroup", chat_id=chat_id, media=media)
    rows = [[(f"{k + 1}. {SHORT[i]}", f"want:{i}") for k, (i, n, d) in list(enumerate(ITEMS))[j:j + 2]]
            for j in range(0, len(ITEMS), 2)]
    rows += [[MENU[1]], [("← В меню", "menu:home")]]
    send(chat_id, "Что понравилось? Нажмите на номер украшения 👇\nНе нашли нужное, сделаем под вас", rows=rows)


def ask_contact(chat_id, text):
    send(chat_id, text, keyboard=PHONE_KB)


def admin_requests(chat_id):
    reqs = state["requests"][-10:]
    lines = [f"• {r['kind']}\n   {r['what']}\n   {r['name']} · {r.get('phone', '-')}" for r in reqs]
    parts = ["📋 Заявки\n" + ("\n".join(lines) or "пока нет, оформите заказ сами как покупатель и посмотрите, что придёт сюда")]
    if state["questions"]:
        parts.append("💬 Вопросы\n" + "\n".join(f"• {q['name']}: {q['text']}" for q in state["questions"][-5:]))
    send(chat_id, "\n\n".join(parts), keyboard=ADMIN_KB)


def admin_stats(chat_id):
    count = lambda k: sum(1 for r in state["requests"] if r["kind"].startswith(k))
    send(chat_id, f"📊 Статистика\n\n👭 людей в базе бота: {len(state['clients'])}\n"
                  f"👀 смотрели каталог: {len(state['leads'])}\n"
                  f"🛍 заказов из каталога: {count('Заказ')}\n"
                  f"💍 индивидуальных заказов: {count('На заказ')}\n"
                  f"🗓 записей в мастерскую: {count('Запись')}\n"
                  f"💬 вопросов: {len(state['questions'])}", keyboard=ADMIN_KB)


def finish(chat_id, user, st, phone):
    if st["kind"] == "order":
        kind, what = "Заказ из каталога", f"{st['item']}, {st['delivery']}"
        reply = f"Заявка у мастера ✅\n\n{st['item']}\n{st['delivery']}\n\nАлёна напишет вам с ценой и сроками 🖤"
    elif st["kind"] == "custom":
        kind, what = "На заказ", f"{st['type']}: {st['idea']} ({st['term']})"
        reply = "Спасибо! Алёна посмотрит идею и напишет вам, обсудите эскиз и цену 🖤"
    else:
        kind, what = "Запись в мастерскую", f"{ru_day(st['day'])}, {st['time']}, {st['why']}"
        reply = (f"Вы записаны ✅\n\n📅 {ru_day(st['day'])}, {st['time']}\n📍 {ADDRESS}\n\n"
                 "Мастер подтвердит время. Накануне пришлю напоминание")
    state["requests"].append({"kind": kind, "what": what, "name": who(user), "phone": phone, "uid": str(chat_id)})
    lead = state["leads"].get(str(chat_id))
    if lead:
        lead["bought"] = True
    call("sendMessage", chat_id=chat_id, text="Спасибо 🖤", reply_markup={"remove_keyboard": True})
    send(chat_id, reply, buttons=[("← В меню", "menu:home")])
    notify_admins(f"🔔 {kind}\n{what}\n👤 {who(user)}\n📱 {phone}")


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
            send(chat_id, "Это кабинет мастера 👑\nсюда приходят заказы, записи и вопросы", keyboard=ADMIN_KB)
        else:
            greet(chat_id)
        return
    if text == "/cancel":
        pending.pop(uid, None)
        call("sendMessage", chat_id=chat_id, text="Отменил", reply_markup={"remove_keyboard": True})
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
            pending.pop(uid, None)
            state["admins"].remove(chat_id)
            call("sendMessage", chat_id=chat_id, text="Вышли из кабинета", reply_markup={"remove_keyboard": True})
            return greet(chat_id)
        if text == "📣 Рассылка по базе":
            pending[uid] = {"step": "broadcast"}
            send(chat_id, f"Напишите текст, отправлю его всем, кто есть в базе бота ({len(state['clients'])})\n\n(отмена /cancel)")
            return

    st = pending.get(uid)
    if st and st.get("step") == "broadcast":
        if not text:
            send(chat_id, "Пока умею рассылать только текст")
            return
        del pending[uid]
        for c in state["clients"]:
            send(int(c), text, buttons=[MENU[0]])
        send(chat_id, f"Отправил {len(state['clients'])} людям ✅", keyboard=ADMIN_KB)
        return
    if st and st.get("step") == "idea":
        if not text:
            send(chat_id, "Опишите идею текстом, пожалуйста")
            return
        st["idea"], st["step"] = text[:300], "term"
        send(chat_id, "К какой дате нужно?", buttons=[(v, f"term:{k}") for k, v in TERMS.items()])
        return
    if st and st.get("step") == "phone":
        phone = (msg.get("contact") or {}).get("phone_number") or text
        if len(re.sub(r"\D", "", phone)) < 10 and not phone.startswith("@"):
            ask_contact(chat_id, "Нажмите кнопку ниже, напишите номер цифрами или ник через @ 🙂")
            return
        del pending[uid]
        return finish(chat_id, user, st, phone)
    if st and st.get("step") == "ask":
        if not text:
            send(chat_id, "Напишите вопрос текстом, пожалуйста")
            return
        del pending[uid]
        state["questions"].append({"name": who(user), "text": text})
        notify_admins(f"💬 Вопрос от {who(user)}\n\n{text}")
        send(chat_id, "Передал мастеру, ответ придёт сюда же 🖤", buttons=[("← В меню", "menu:home")])
        return

    remember(chat_id, user)
    greet(chat_id)


def on_callback(cb):
    call("answerCallbackQuery", callback_query_id=cb["id"])
    chat_id = cb["message"]["chat"]["id"]
    uid = str(chat_id)
    user = cb["from"]
    kind, _, arg = cb["data"].partition(":")
    remember(chat_id, user)

    if kind == "menu":
        pending.pop(uid, None)
        if arg == "home":
            greet(chat_id)
        elif arg == "catalog":
            show_catalog(chat_id, user)
        elif arg == "custom":
            send(chat_id, "💍 Сделаем украшение под вас. Что хотите?",
                 rows=[[(k, f"kind:{k}") for k in KINDS[i:i + 3]] for i in (0, 3)])
        elif arg == "visit":
            send(chat_id, f"🗓 Мастерская: {ADDRESS}\nпо предварительной записи. Выберите день 👇",
                 rows=[[(ru_day(d), f"vday:{d}") for d in next_days()[i:i + 2]] for i in range(0, 6, 2)])
        elif arg == "where":
            send(chat_id, f"📍 {ADDRESS}\nПриходите по записи, так мастер точно будет на месте",
                 buttons=[("Открыть в Яндекс Картах", MAPS), ("🗓 Записаться", "menu:visit"), ("← В меню", "menu:home")])
        elif arg == "ask":
            pending[uid] = {"step": "ask"}
            send(chat_id, "Напишите вопрос, передам Алёне 🖤")
        elif arg == "owner":
            if chat_id not in state["admins"]:
                state["admins"].append(chat_id)
                state["clients"].pop(uid, None)
            send(chat_id, "Это кабинет мастера 👑\nсюда приходят заказы, записи и вопросы\n\n"
                          "попробуйте: выйдите из кабинета, закажите украшение как покупатель, и сюда придёт уведомление",
                 keyboard=ADMIN_KB)
    elif kind == "want":
        name = ITEM.get(arg, ("Украшение", ""))[0]
        pending[uid] = {"step": "delivery", "kind": "order", "item": name}
        send(chat_id, f"{name}, отличный выбор ✨\nКак удобнее получить?",
             buttons=[(v, f"dlv:{k}") for k, v in DELIVERY.items()])
    elif kind == "dlv":
        drop_buttons(cb)
        st = pending.get(uid) or {"kind": "order", "item": "Украшение"}
        st.update(step="phone", delivery=DELIVERY.get(arg, arg))
        pending[uid] = st
        ask_contact(chat_id, "Оставьте телефон или ник в Telegram, мастер напишет с ценой и сроками")
    elif kind == "kind":
        drop_buttons(cb)
        pending[uid] = {"step": "idea", "kind": "custom", "type": arg}
        send(chat_id, "Опишите идею в паре слов: настроение, камни, металл, к какому событию")
    elif kind == "term":
        drop_buttons(cb)
        st = pending.get(uid) or {"kind": "custom", "type": "Украшение", "idea": "-"}
        st.update(step="phone", term=TERMS.get(arg, arg))
        pending[uid] = st
        ask_contact(chat_id, "Оставьте телефон или ник, мастер обсудит эскиз и цену")
    elif kind == "vday":
        drop_buttons(cb)
        send(chat_id, f"{ru_day(arg)}, во сколько удобно?",
             rows=[[(t, f"vtime:{arg}|{t}") for t in TIMES[:2]], [(t, f"vtime:{arg}|{t}") for t in TIMES[2:]]])
    elif kind == "vtime":
        drop_buttons(cb)
        day, _, t = arg.partition("|")
        pending[uid] = {"step": "why", "kind": "visit", "day": day, "time": t}
        send(chat_id, "Зачем приходите?", buttons=[(v, f"why:{k}") for k, v in WHY.items()])
    elif kind == "why":
        drop_buttons(cb)
        st = pending.get(uid) or {"kind": "visit", "day": next_days()[0], "time": TIMES[0]}
        st.update(step="phone", why=WHY.get(arg, arg))
        pending[uid] = st
        ask_contact(chat_id, "Оставьте телефон, чтобы мастер подтвердил время")
    save()


def background_jobs():
    changed = False
    t = time.time()
    for uid, lead in state["leads"].items():
        if lead.get("bought") or lead["followed"] or t - lead["ts"] < FOLLOWUP_AFTER_SEC:
            continue
        lead["followed"] = changed = True
        send(int(uid), "Вы смотрели каталог Amatemea 🖤\n\n"
                       "Если какое-то украшение понравилось или хочется своё, напишите, Алёна подскажет",
             buttons=[MENU[0], ("💬 Написать мастеру", "menu:ask")])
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
