"""Bot for Amatemea, jewelry workshop of Alyona (t.me/amatemea, amatemea.ru, Электрозаводская 21 к41).

Orders used to go through Instagram direct, WhatsApp and TG DMs; the workshop is by appointment.
The bot:
  - catalog by section; the owner adds, edits and deletes pieces herself from the bot
  - order a piece: delivery choice, contact
  - custom order: type, idea, deadline, contact
  - workshop appointment: day, time, purpose, contact
  - how to get there, question to the master
  - follow-up to those who looked at the catalog and did not order
Owner (/admin <code>): products, requests, stats, broadcast to everyone in the bot.
"""
import datetime as dt
import json
import pathlib
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).parent
TOKEN = (HERE / "token.txt").read_text(encoding="utf-8").strip()
API = f"https://api.telegram.org/bot{TOKEN}/"
STATE_FILE = HERE / "state.json"
CODE_FILE = HERE / "admin_code.txt"
MSK = dt.timezone(dt.timedelta(hours=3))
FOLLOWUP_AFTER_SEC = 2 * 3600
IMG = "https://endermen4ick.github.io/amatemea/img/"
ADDRESS = "Москва, ул. Электрозаводская, 21 к41"
MAPS = "https://yandex.ru/maps/?text=" + urllib.parse.quote("Москва Электрозаводская 21 к41")
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
TIMES = ["12:00", "14:00", "16:00", "18:30"]

CATS = ["На шею", "Серьги", "Каффы", "Темляки", "Докуриватели"]
SEED = [  # pieces from the channel, shown until the owner replaces them
    (902, 0, "", "Чокер «Грибочек»", "Маленький талисман с лесной магией. Чокер из натуральных камней с грибочком"),
    (849, 0, "", "Жемчужный чокер HOT", "Жемчуг разных форм и оттенков с серебряными буквами, покрытыми родием"),
    (816, 0, "", "Кулон «Португальский кораблик»", "Ажурное унисекс-украшение редкой формы"),
    (813, 0, "", "Кулон-осьминог с жемчужиной", "Морская стихия в эстетике high fashion"),
    (786, 0, "", "Кулон «Рыба-удильщик»", "Серебро и камень-«фонарик». Унисекс, редкий и немного дерзкий"),
    (736, 0, "", "Кулон с ложечкой", "Ложечка выдвигается в один момент: для десерта, кофе и спонтанных «хочу»"),
    (883, 1, "", "Серьги SEX & LOVE", "Две серьги, две стороны: энергия желания и нежность"),
    (845, 1, "", "Серьги «Грани силы»", "Чёткие линии и дерзкий характер. Женственность бывает острой"),
    (814, 1, "", "Моносерьга «Сколопендра»", "Пластичная, почти скульптурная форма. Сильный акцент образа"),
    (740, 1, "", "Серьги-кольца с шипами", "Аккуратный блеск и дерзкий акцент. Два размера: 3,5 и 5 см"),
    (751, 1, "", "Серьги-кокошники «4 стихии»", "Сила природы и красота русского образа"),
    (637, 2, "", "Кафф", "Лёгкий и удобный в носке, дополнит любой образ"),
    (857, 2, "", "Кафф с нанокерамикой", "Тот же кафф с цветным нанокерамическим покрытием"),
    (831, 3, "", "Темляк «Ажурная рыба»", "Бронзовая бусина ручной работы. Для ножа, ключей или как брелок"),
    (904, 4, "", "Докуриватель для сигар", "Авторская работа на заказ. Подарок мужчине, у которого всё есть"),
]
DELIVERY = {"pick": "Самовывоз из мастерской", "msk": "Доставка по Москве", "rf": "Доставка СДЭК по России"}
KINDS = CATS + ["Другое"]
TERMS = {"free": "Не срочно", "2w": "До 2 недель", "ny": "К Новому году"}
WHY = {"look": "Посмотреть и примерить", "take": "Забрать заказ", "talk": "Обсудить индивидуальный заказ"}

if not CODE_FILE.exists():
    CODE_FILE.write_text(secrets.token_hex(3), encoding="utf-8")
ADMIN_CODE = CODE_FILE.read_text(encoding="utf-8").strip()


def default_state():
    return {"admins": [], "clients": {}, "pending": {}, "requests": [], "questions": [], "leads": {}}


def seed_products():
    return [{"id": str(i), "cat": c, "name": n, "desc": d, "price": pr, "photo": f"{IMG}{i}.jpg"} for i, c, pr, n, d in SEED]


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return default_state()


state = load_state()
pending = state.setdefault("pending", {})
products = state.setdefault("products", seed_products())
state.setdefault("next_id", 1)
state.setdefault("pay_info", "")  # empty: no payment in the bot, the master writes to the buyer herself
awaiting = state.setdefault("await", {})  # uid -> request index waiting for a receipt


def save():
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def call(method, **params):
    data = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in params.items()}
    body = urllib.parse.urlencode(data).encode()
    # the PythonAnywhere proxy sometimes answers 503 for a few seconds: retry so messages are not lost
    # hiding old buttons and the button spinner are cosmetic: one try, so a proxy outage does not slow the answer
    tries = 1 if method in ("answerCallbackQuery", "editMessageReplyMarkup") else 5
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(API + method, data=body), timeout=40) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:  # Telegram refused the request itself, retrying won't help
            print("API error", method, e, e.read()[:200], flush=True)
            return {"ok": False}
        except Exception as e:
            print("API error", method, f"try {attempt + 1}/{tries}", e, flush=True)
            if attempt + 1 < tries:
                time.sleep(2 ** attempt)  # 1, 2, 4, 8 s: proxy outages last several seconds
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
    return call("sendMessage", **params)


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


def notify_admins(text, uid=None):
    """uid: the buyer's chat, adds a button to answer them through the bot."""
    for a in state["admins"]:
        if uid:
            send(a, text, buttons=[("✍️ Ответить через бота", f"reply:{uid}")])
        else:
            send(a, text, keyboard=ADMIN_KB)


def remember(chat_id, user):
    if chat_id not in state["admins"]:
        state["clients"].setdefault(str(chat_id), who(user))


MENU = [("🛍 Каталог", "menu:catalog"), ("💍 Украшение на заказ", "menu:custom"),
        ("🗓 Записаться в мастерскую", "menu:visit"), ("📍 Как добраться", "menu:where"),
        ("💬 Написать мастеру", "menu:ask")]
ADMIN_KB = [[{"text": "➕ Добавить товар"}, {"text": "🗂 Мои товары"}],
            [{"text": "📋 Заявки"}, {"text": "📊 Статистика"}, {"text": "💳 Реквизиты"}],
            [{"text": "📣 Рассылка по базе"}, {"text": "↩️ Выйти из кабинета"}]]
SKIP_KB = [[{"text": "Пропустить"}]]
ADMIN_HELP = ("Это кабинет мастера 👑\nсюда приходят заказы, записи и вопросы\n\n"
              "➕ Добавить товар: выбираете раздел, присылаете фото, название и цену\n"
              "🗂 Мои товары: поменять цену, название, описание, фото или удалить\n"
              "💳 Реквизиты: куда покупатели переводят оплату. заказ считается оплаченным, только когда вы подтвердите чек\n\n"
              "чтобы посмотреть бота глазами покупателя, нажмите «Выйти из кабинета». "
              "вернуться сюда можно командой /admin " + "{code}")
PHONE_KB = [[{"text": "📱 Отправить мой номер", "request_contact": True}]]


def greet(chat_id):
    send(chat_id, "Привет 🖤\nЭто мастерская Amatemea\n\n"
                  "Авторские украшения ручной работы для повседневной жизни и вечеринок. "
                  "Мастер может работать над одним изделием несколько дней.\n\n"
                  "Здесь можно выбрать украшение, заказать своё или записаться в мастерскую 👇", buttons=MENU)


def fmt_price(text):
    digits = re.sub(r"\D", "", text)
    # "от 3000 до 5000" would glue into one huge number, so ask again instead
    return f"{int(digits):,}".replace(",", " ") if digits and len(digits) <= 7 and int(digits) > 0 else ""


def by_id(pid):
    return next((p for p in products if p["id"] == pid), None)


def in_cat(c):
    return [p for p in products if p["cat"] == c]


def caption(p, num=None):
    head = f"{num}. {p['name']}" if num else p["name"]
    price = f"{p['price']} ₽" if p["price"] else "цена по запросу"
    return f"{head}\n{price}" + (f"\n{p['desc']}" if p["desc"] else "")


def short(name, n=28):
    return name if len(name) <= n else name[:n - 1].rstrip() + "…"


def show_catalog(chat_id, user):
    if chat_id not in state["admins"]:  # the owner should not get the "you looked at the catalog" nudge
        state["leads"].setdefault(str(chat_id), {"name": who(user), "ts": time.time(), "followed": False, "bought": False})
    rows = [[(f"{CATS[i]} ({len(in_cat(i))})", f"cat:{i}") for i in range(j, min(j + 2, len(CATS)))]
            for j in range(0, len(CATS), 2)]
    rows += [[MENU[1]], [("← В меню", "menu:home")]]
    send(chat_id, "🛍 Каталог Amatemea, каждое украшение сделано вручную\n\nВыберите раздел 👇", rows=rows)


def show_cat(chat_id, c):
    items = in_cat(c)
    if not items:
        send(chat_id, f"В разделе «{CATS[c]}» скоро появятся украшения 🖤\nМожно заказать своё",
             buttons=[MENU[1], ("← Каталог", "menu:catalog")])
        return
    for j in range(0, len(items), 10):
        chunk = items[j:j + 10]
        if len(chunk) == 1:
            call("sendPhoto", chat_id=chat_id, photo=chunk[0]["photo"], caption=caption(chunk[0], j + 1))
        else:
            call("sendMediaGroup", chat_id=chat_id, media=[
                {"type": "photo", "media": p["photo"], "caption": caption(p, j + k + 1)} for k, p in enumerate(chunk)])
    rows = [[(f"{k + 1}. {short(p['name'])}", f"want:{p['id']}") for k, p in list(enumerate(items))[j:j + 2]]
            for j in range(0, len(items), 2)]
    rows += [[MENU[1]], [("← Каталог", "menu:catalog")]]
    send(chat_id, f"{CATS[c]}: что понравилось? Нажмите на номер 👇\nНе нашли нужное, сделаем под вас", rows=rows)


def admin_products(chat_id):
    send(chat_id, "🗂 Какой раздел открыть?",
         rows=[[(f"{CATS[i]} ({len(in_cat(i))})", f"acat:{i}") for i in range(j, min(j + 2, len(CATS)))]
               for j in range(0, len(CATS), 2)])


def admin_cat(chat_id, c):
    items = in_cat(c)
    if not items:
        send(chat_id, f"В разделе «{CATS[c]}» пока пусто", buttons=[("➕ Добавить сюда", f"addto:{c}")])
        return
    for p in items:
        call("sendPhoto", chat_id=chat_id, photo=p["photo"], caption=caption(p), reply_markup=markup(rows=[
            [("✏️ Цена", f"ed:price|{p['id']}"), ("✏️ Название", f"ed:name|{p['id']}")],
            [("✏️ Описание", f"ed:desc|{p['id']}"), ("🖼 Фото", f"ed:photo|{p['id']}")],
            [("🗑 Удалить", f"del:{p['id']}")]]))
    send(chat_id, f"Это все товары в разделе «{CATS[c]}» ({len(items)})", buttons=[("➕ Добавить сюда", f"addto:{c}")])


def add_start(chat_id, c):
    pending[str(chat_id)] = {"step": "p_photo", "cat": c}
    send(chat_id, f"Раздел «{CATS[c]}»\nПришлите фото украшения 📷\n\n(отмена /cancel)")


def ask_contact(chat_id, text):
    send(chat_id, text, keyboard=PHONE_KB)


def admin_requests(chat_id):
    reqs = state["requests"][-10:]
    lines = [f"• {r['kind']}" + (f" · {r['status']}" if r.get("status") else "") + f"\n   {short(r['what'], 150)}\n   {r['name']} · {r.get('phone', '-')}" for r in reqs]
    parts = ["📋 Заявки\n" + ("\n".join(lines) or "пока нет, оформите заказ сами как покупатель и посмотрите, что придёт сюда")]
    if state["questions"]:
        parts.append("💬 Вопросы\n" + "\n".join(f"• {q['name']}: {short(q['text'], 200)}" for q in state["questions"][-5:]))
    send(chat_id, "\n\n".join(parts)[:4000], keyboard=ADMIN_KB)


def admin_stats(chat_id):
    count = lambda k: sum(1 for r in state["requests"] if r["kind"].startswith(k))
    send(chat_id, f"📊 Статистика\n\n👭 людей в базе бота: {len(state['clients'])}\n"
                  f"👀 смотрели каталог: {len(state['leads'])}\n"
                  f"🛍 заказов из каталога: {count('Заказ')}\n"
                  f"💍 индивидуальных заказов: {count('На заказ')}\n"
                  f"🗓 записей в мастерскую: {count('Запись')}\n"
                  f"💬 вопросов: {len(state['questions'])}", keyboard=ADMIN_KB)


def finish(chat_id, user, st, phone):
    if st["kind"] == "order" and st.get("price") and state["pay_info"]:
        rid = len(state["requests"])
        what = f"{st['item']}, {st['delivery']}"
        state["requests"].append({"kind": "Заказ из каталога", "what": what, "name": who(user), "phone": phone,
                                  "uid": str(chat_id), "status": "ждёт оплату"})
        awaiting[str(chat_id)] = rid
        lead = state["leads"].get(str(chat_id))
        if lead:
            lead["bought"] = True
        call("sendMessage", chat_id=chat_id, text="Спасибо 🖤", reply_markup={"remove_keyboard": True})
        send(chat_id, f"Ваш заказ\n{st['item']}\n{st['delivery']}\n\n💳 К оплате {st['price']} ₽\n{state['pay_info']}\n\n"
                      "После перевода пришлите сюда скриншот чека 📎\nЗаказ уйдёт в работу, как только мастер увидит оплату",
             buttons=[("Отменить заказ", "cancelorder:")])
        notify_admins(f"🔔 Новый заказ, ждёт оплату\n{what}\n👤 {who(user)}\n📱 {phone}\n\nкогда покупатель пришлёт чек, он появится здесь",
                      uid=str(chat_id))
        return
    if st["kind"] == "order":
        kind, what = "Заказ из каталога", f"{st['item']}, {st['delivery']}"
        reply = (f"Заявка у мастера ✅\n\n{st['item']}\n{st['delivery']}\n\n"
                 + ("Алёна напишет вам про оплату и доставку 🖤" if st.get("price") else "Алёна напишет вам с ценой и сроками 🖤"))
    elif st["kind"] == "custom":
        kind, what = "На заказ", f"{st['type']}: {st['idea']} ({st['term']})"
        reply = "Спасибо! Алёна посмотрит идею и напишет вам, обсудите эскиз и цену 🖤"
    else:
        kind, what = "Запись в мастерскую", f"{ru_day(st['day'])}, {st['time']}, {st['why']}"
        reply = (f"Вы записаны ✅\n\n📅 {ru_day(st['day'])}, {st['time']}\n📍 {ADDRESS}\n\n"
                 "Алёна подтвердит время 🖤")
    state["requests"].append({"kind": kind, "what": what, "name": who(user), "phone": phone, "uid": str(chat_id)})
    lead = state["leads"].get(str(chat_id))
    if lead:
        lead["bought"] = True
    call("sendMessage", chat_id=chat_id, text="Спасибо 🖤", reply_markup={"remove_keyboard": True})
    send(chat_id, reply, buttons=[("← В меню", "menu:home")])
    notify_admins(f"🔔 {kind}\n{what}\n👤 {who(user)}\n📱 {phone}", uid=str(chat_id))


def add_step(chat_id, msg, text, st):
    uid = str(chat_id)
    if st["step"] == "p_photo":
        if not msg.get("photo"):
            send(chat_id, "Нужна фотография 📷 пришлите её как фото, не файлом (отмена /cancel)" if msg.get("document")
                 else "Нужна фотография 📷 (отмена /cancel)")
            return
        st["photo"], st["step"] = msg["photo"][-1]["file_id"], "p_name"
        if msg.get("caption"):
            text = msg["caption"].strip()
        else:
            send(chat_id, "Как называется украшение?")
            return
    if st["step"] == "p_name":
        if not text:
            send(chat_id, "Напишите название текстом")
            return
        st["name"], st["step"] = text[:60], "p_price"
        send(chat_id, "Цена в рублях? Только число, например 4500\nили «Пропустить», тогда будет «цена по запросу»", keyboard=SKIP_KB)
        return
    if st["step"] == "p_price":
        price = "" if text == "Пропустить" else fmt_price(text)
        if text != "Пропустить" and not price:
            send(chat_id, "Напишите цену числом, например 4500", keyboard=SKIP_KB)
            return
        st["price"], st["step"] = price, "p_desc"
        send(chat_id, "Короткое описание: камни, металл, размер. Или «Пропустить»", keyboard=SKIP_KB)
        return
    if st["step"] == "p_desc":
        p = {"id": f"n{state['next_id']}", "cat": st["cat"], "name": st["name"], "price": st["price"],
             "desc": "" if text == "Пропустить" else text[:200], "photo": st["photo"]}
        state["next_id"] += 1
        products.append(p)
        del pending[uid]
        call("sendPhoto", chat_id=chat_id, photo=p["photo"], caption="Добавил в каталог ✅\n\n" + caption(p),
             reply_markup=markup(buttons=[("➕ Ещё в этот раздел", f"addto:{p['cat']}")]))
        send(chat_id, f"Теперь в разделе «{CATS[p['cat']]}» {len(in_cat(p['cat']))} шт.", keyboard=ADMIN_KB)


def on_message(msg):
    try:
        _on_message(msg)
    except Exception as e:  # never leave the buyer without an answer
        print("message error", repr(e), flush=True)
        chat_id = msg["chat"]["id"]
        pending.pop(str(chat_id), None)
        send(chat_id, "Что-то пошло не так, давайте начнём заново 🖤")
        greet(chat_id)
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
            pending.pop(uid, None)
            send(chat_id, ADMIN_HELP.format(code=ADMIN_CODE), keyboard=ADMIN_KB)
        else:
            greet(chat_id)
        return
    if text == "/cancel":
        pending.pop(uid, None)
        if is_admin:
            send(chat_id, "Отменил", keyboard=ADMIN_KB)
        else:
            call("sendMessage", chat_id=chat_id, text="Отменил", reply_markup={"remove_keyboard": True})
        return
    if text.startswith("/start"):
        pending.pop(uid, None)
    if is_admin:
        if text == "➕ Добавить товар":
            pending.pop(uid, None)
            send(chat_id, "В какой раздел добавить?",
                 rows=[[(CATS[i], f"addto:{i}") for i in range(j, min(j + 2, len(CATS)))] for j in range(0, len(CATS), 2)])
            return
        if text == "🗂 Мои товары":
            pending.pop(uid, None)
            return admin_products(chat_id)
        if text == "💳 Реквизиты":
            pending[uid] = {"step": "payinfo"}
            now_txt = (f"Сейчас покупатели видят так:\n{state['pay_info']}" if state["pay_info"] else
                       "Сейчас оплата в боте выключена, после заказа вы пишете покупателю сами")
            send(chat_id, f"{now_txt}\n\nЧтобы покупатели оплачивали прямо в боте, напишите реквизиты: банк, номер карты "
                          "или телефона, имя получателя. Заказ станет оплаченным, только когда вы подтвердите чек\n\n"
                          "Напишите «выключить», чтобы убрать оплату из бота\n\n(отмена /cancel)")
            return
        if text == "📋 Заявки":
            pending.pop(uid, None)
            return admin_requests(chat_id)
        if text == "📊 Статистика":
            pending.pop(uid, None)
            return admin_stats(chat_id)
        if text == "↩️ Выйти из кабинета":
            pending.pop(uid, None)  # stays an admin, so orders and receipts still reach this chat
            call("sendMessage", chat_id=chat_id, text="Вышли из кабинета, заказы и чеки будут приходить сюда же. "
                                                     "Вернуться: /admin", reply_markup={"remove_keyboard": True})
            return greet(chat_id)
        if text == "📣 Рассылка по базе":
            pending[uid] = {"step": "broadcast"}
            send(chat_id, f"Напишите текст, отправлю его всем, кто есть в базе бота ({len(state['clients'])})\n\n(отмена /cancel)")
            return

    st = pending.get(uid)
    if is_admin and st and st.get("step", "").startswith("p_"):
        return add_step(chat_id, msg, text, st)
    if is_admin and st and st.get("step") == "edit":
        p = by_id(st["pid"])
        del pending[uid]
        if not p:
            send(chat_id, "Этого товара уже нет", keyboard=ADMIN_KB)
            return
        if st["field"] == "price":
            price = "" if text == "Пропустить" else fmt_price(text)
            if text != "Пропустить" and not price:
                pending[uid] = st
                send(chat_id, "Напишите цену числом, например 4500, или «Пропустить»", keyboard=SKIP_KB)
                return
            p["price"] = price
        elif st["field"] == "photo":
            if not msg.get("photo"):
                pending[uid] = st
                send(chat_id, "Пришлите новое фото как фото, не файлом (отмена /cancel)")
                return
            p["photo"] = msg["photo"][-1]["file_id"]
        elif st["field"] == "name":
            if not text or text == "Пропустить":
                pending[uid] = st
                send(chat_id, "Напишите новое название текстом (отмена /cancel)")
                return
            p["name"] = text[:60]
        else:
            if not text:
                pending[uid] = st
                send(chat_id, "Напишите описание текстом или «Пропустить»", keyboard=SKIP_KB)
                return
            p["desc"] = "" if text == "Пропустить" else text[:200]
        call("sendPhoto", chat_id=chat_id, photo=p["photo"], caption="Сохранил ✅\n\n" + caption(p), reply_markup=markup(rows=[
            [("✏️ Цена", f"ed:price|{p['id']}"), ("✏️ Название", f"ed:name|{p['id']}")],
            [("✏️ Описание", f"ed:desc|{p['id']}"), ("🖼 Фото", f"ed:photo|{p['id']}")],
            [("🗑 Удалить", f"del:{p['id']}")]]))
        send(chat_id, "Что дальше?", keyboard=ADMIN_KB)
        return
    if is_admin and st and st.get("step") == "payinfo":
        if not text:
            send(chat_id, "Напишите реквизиты текстом")
            return
        del pending[uid]
        if text.lower() == "выключить":
            state["pay_info"] = ""
            send(chat_id, "Оплату в боте выключил ✅ после заказа пишете покупателю сами", keyboard=ADMIN_KB)
            return
        state["pay_info"] = text[:300]
        send(chat_id, f"Сохранил ✅ теперь после заказа покупатели увидят:\n{state['pay_info']}\n\n"
                      "и пришлют сюда чек, а вы подтвердите оплату кнопкой", keyboard=ADMIN_KB)
        return
    if is_admin and st and st.get("step") == "reply":
        if not text and not msg.get("message_id"):
            send(chat_id, "Напишите ответ текстом (отмена /cancel)")
            return
        del pending[uid]
        back = markup(buttons=[("💬 Ответить мастеру", "menu:ask"), ("← В меню", "menu:home")])
        if text:
            res = call("sendMessage", chat_id=int(st["to"]), text=f"💬 Алёна:\n\n{text}", reply_markup=back)
        else:  # a photo, voice or video goes to the buyer as it is, signed in its caption
            cap = "💬 Алёна" + (f"\n\n{msg['caption']}" if msg.get("caption") else "")
            res = call("copyMessage", chat_id=int(st["to"]), from_chat_id=chat_id, message_id=msg["message_id"],
                       caption=cap, reply_markup=back)
            if not res.get("ok", True):  # stickers and round videos have no caption
                res = call("sendMessage", chat_id=int(st["to"]), text="💬 Алёна:")
                if res.get("ok", True):
                    res = call("copyMessage", chat_id=int(st["to"]), from_chat_id=chat_id,
                               message_id=msg["message_id"], reply_markup=back)
        send(chat_id, "Отправил ✅" if res.get("ok", True) else "Не получилось отправить, возможно человек остановил бота",
             keyboard=ADMIN_KB)
        return
    if uid in awaiting and not (msg.get("photo") or msg.get("document")) and not st and text and not text.startswith("/"):
        send(chat_id, f"Пришлите скриншот или фото чека 📎\nбез него мастер не увидит, что оплата ваша\n\n{state['pay_info']}",
             buttons=[("Отменить заказ", "cancelorder:"), ("← В меню", "menu:home")])
        return
    if uid in awaiting and (msg.get("photo") or msg.get("document")):
        photo = (msg.get("photo") or [{}])[-1].get("file_id")
        doc = (msg.get("document") or {}).get("file_id")
        rid = awaiting.pop(uid)
        r = state["requests"][rid]
        r["status"] = "чек на проверке"
        cap = f"🧾 Чек по заказу\n{r['what']}\n👤 {r['name']}\n📱 {r['phone']}\n\nпроверьте поступление в банке"
        kb = markup(rows=[[("✅ Оплата пришла", f"payok:{rid}"), ("❌ Не вижу оплату", f"payno:{rid}")]])
        for a in state["admins"]:
            if photo:
                call("sendPhoto", chat_id=a, photo=photo, caption=cap, reply_markup=kb)
            else:
                call("sendDocument", chat_id=a, document=doc, caption=cap, reply_markup=kb)
        send(chat_id, "Чек у мастера 🖤\nкак только Алёна подтвердит оплату, напишу вам здесь")
        return
    if st and st.get("step") == "broadcast":
        if not text:
            send(chat_id, "Пока умею рассылать только текст")
            return
        del pending[uid]
        got = sum(1 for c in list(state["clients"]) if send(int(c), text, buttons=[MENU[0]]).get("ok", True))
        send(chat_id, f"Рассылка отправлена ✅\nполучили {got} из {len(state['clients'])}"
                      + ("\nостальные остановили бота" if got < len(state["clients"]) else ""), keyboard=ADMIN_KB)
        return
    if st and st.get("step") == "term" and text and not text.startswith("/"):
        # a buyer may type the date instead of pressing a button: take it as the answer
        st.update(step="phone", term=text[:60])
        ask_contact(chat_id, "Оставьте телефон или ник, мастер обсудит эскиз и цену")
        return
    if st and st.get("step") in ("delivery", "why") and not (text or "").startswith("/"):
        if st["step"] == "delivery":
            send(chat_id, "Выберите кнопкой, как удобнее получить 👇",
                 buttons=[(v, f"dlv:{k}") for k, v in DELIVERY.items()] + [("← В меню", "menu:home")])
        else:
            send(chat_id, "Выберите кнопкой, зачем приходите 👇",
                 buttons=[(v, f"why:{k}") for k, v in WHY.items()] + [("← В меню", "menu:home")])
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
        if not text and not msg.get("message_id"):
            send(chat_id, "Напишите вопрос текстом, пожалуйста")
            return
        del pending[uid]
        if text:
            state["questions"].append({"name": who(user), "text": text})
            notify_admins(f"💬 Вопрос от {who(user)}\n\n{text}", uid=uid)
        else:  # a photo, voice or video: copy it to the owner as it is
            label = (msg.get("caption") or "").strip() or "фото или голосовое"
            state["questions"].append({"name": who(user), "text": f"[{label}]"})
            for a in state["admins"]:
                call("copyMessage", chat_id=a, from_chat_id=chat_id, message_id=msg["message_id"])
            notify_admins(f"💬 Вопрос от {who(user)}, вложение выше", uid=uid)
        send(chat_id, "Передал мастеру, ответ придёт сюда же 🖤", buttons=[("← В меню", "menu:home")])
        return

    remember(chat_id, user)
    greet(chat_id)


def on_callback(cb):
    try:
        _on_callback(cb)
    except Exception as e:  # a button from an old or broken message: never leave the buyer without an answer
        print("stale button", cb.get("data"), repr(e), flush=True)
        pending.pop(str(cb["message"]["chat"]["id"]), None)
        send(cb["message"]["chat"]["id"], "Эта кнопка устарела, вот свежее меню 🖤")
        greet(cb["message"]["chat"]["id"])


def _on_callback(cb):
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
            send(chat_id, "Напишите вопрос, передам Алёне 🖤\nможно приложить фото")
    elif kind == "cat" and arg.isdigit() and int(arg) < len(CATS):
        show_cat(chat_id, int(arg))
    elif kind == "cat":
        show_catalog(chat_id, user)
    elif kind in ("acat", "addto", "ed", "del", "delok", "payok", "payno", "reply") and chat_id not in state["admins"]:
        greet(chat_id)
    elif kind == "reply":
        pending[uid] = {"step": "reply", "to": arg}
        name = state["clients"].get(arg, "покупателя")
        send(chat_id, f"Напишите ответ для {name}, можно фото или голосовое. Бот перешлёт его от вашего имени\n\n(отмена /cancel)")
    elif kind == "cancelorder":
        rid = awaiting.pop(uid, None)
        if rid is None:
            send(chat_id, "Этот заказ уже оплачен или отменён 🖤", buttons=[("← В меню", "menu:home")])
        else:
            r = state["requests"][rid]
            r["status"] = "отменён"
            drop_buttons(cb)
            send(chat_id, "Заказ отменили. Если передумаете, он всегда есть в каталоге 🖤", buttons=[MENU[0], ("← В меню", "menu:home")])
            notify_admins(f"↩️ Покупатель отменил заказ\n{r['what']}\n👤 {r['name']}")
    elif kind == "acat":
        admin_cat(chat_id, int(arg))
    elif kind == "addto":
        add_start(chat_id, int(arg))
    elif kind == "ed":
        field, _, pid = arg.partition("|")
        p = by_id(pid)
        if not p:
            send(chat_id, "Этого товара уже нет")
        else:
            pending[uid] = {"step": "edit", "field": field, "pid": pid}
            ask = {"price": "Новая цена числом, или «Пропустить», тогда будет «цена по запросу»",
                   "photo": "Пришлите новое фото 📷",
                   "name": "Новое название", "desc": "Новое описание, или «Пропустить», чтобы убрать"}[field]
            send(chat_id, f"{p['name']}\n{ask}\n\n(отмена /cancel)", keyboard=SKIP_KB if field in ("price", "desc") else None)
    elif kind == "del":
        p = by_id(arg)
        if p:
            send(chat_id, f"Удалить из каталога?\n{p['name']}", rows=[[("🗑 Да, удалить", f"delok:{arg}"), ("Нет", "noop:")]])
        else:
            send(chat_id, "Этот товар уже удалён", keyboard=ADMIN_KB)
    elif kind == "delok":
        drop_buttons(cb)
        p = by_id(arg)
        if p:
            products.remove(p)
            send(chat_id, f"Удалил ✅\n{p['name']}", keyboard=ADMIN_KB)
        else:
            send(chat_id, "Этот товар уже удалён", keyboard=ADMIN_KB)
    elif kind in ("payok", "payno"):
        drop_buttons(cb)
        r = state["requests"][int(arg)]
        if r.get("status") != "чек на проверке":
            send(chat_id, f"Этот заказ уже {r.get('status') or 'обработан'}\n{r['what']}", keyboard=ADMIN_KB)
        elif kind == "payok":
            r["status"] = "оплачен"
            lead = state["leads"].get(r["uid"])
            if lead:
                lead["bought"] = True
            send(int(r["uid"]), f"Оплата получена ✅\n\n{r['what']}\nзаказ в работе, Алёна напишет, когда будет готово 🖤",
                 buttons=[("← В меню", "menu:home")])
            send(chat_id, f"Отметил оплаченным ✅ покупателю написал\n{r['what']}", keyboard=ADMIN_KB)
        else:
            r["status"] = "ждёт оплату"
            awaiting[r["uid"]] = int(arg)
            send(int(r["uid"]), f"Мастер пока не видит оплату 🙏\n\n{state['pay_info']}\n\n"
                                "проверьте перевод и пришлите чек ещё раз",
                 buttons=[("Отменить заказ", "cancelorder:"), ("← В меню", "menu:home")])
            send(chat_id, "Написал покупателю, что оплаты пока нет", keyboard=ADMIN_KB)
    elif kind == "noop":
        drop_buttons(cb)
    elif kind == "want":
        p = by_id(arg)
        name = (p["name"] + (f", {p['price']} ₽" if p["price"] else "")) if p else "Украшение"
        pending[uid] = {"step": "delivery", "kind": "order", "item": name, "price": p["price"] if p else ""}
        send(chat_id, f"{name}, отличный выбор ✨\nКак удобнее получить?",
             buttons=[(v, f"dlv:{k}") for k, v in DELIVERY.items()])
    elif kind == "dlv":
        drop_buttons(cb)
        st = pending.get(uid)
        if not st or st.get("kind") != "order":  # a button from an old message
            st = {"kind": "order", "item": "Украшение", "price": ""}
        st.update(step="phone", delivery=DELIVERY.get(arg, arg))
        pending[uid] = st
        ask_contact(chat_id, "Оставьте телефон или ник в Telegram, чтобы мастер с вами связался"
                    if st.get("price") else "Оставьте телефон или ник в Telegram, мастер напишет с ценой и сроками")
    elif kind == "kind":
        drop_buttons(cb)
        pending[uid] = {"step": "idea", "kind": "custom", "type": arg}
        send(chat_id, "Опишите идею в паре слов: настроение, камни, металл, к какому событию")
    elif kind == "term":
        drop_buttons(cb)
        st = pending.get(uid)
        if not st or st.get("kind") != "custom" or "idea" not in st:
            st = {"kind": "custom", "type": "Украшение", "idea": "-"}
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
        st = pending.get(uid)
        if not st or st.get("kind") != "visit":
            st = {"kind": "visit", "day": next_days()[0], "time": TIMES[0]}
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
