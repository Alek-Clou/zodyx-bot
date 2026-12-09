import telebot
import json
import os
import time
import threading
import requests
from datetime import datetime
from urllib.parse import quote
from telebot.types import LabeledPrice, ReplyKeyboardMarkup, InlineKeyboardMarkup, InlineKeyboardButton

# ==================== НАСТРОЙКИ ====================

TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    raise SystemExit("Не найдена переменная окружения BOT_TOKEN")

DEV_ID = int(os.environ.get("DEV_ID", "7717764991"))
# /full/ — открывает только сам сайт на весь экран, без редактора и кода
SITE_LINK = "https://codepen.io/zflffgaw-the-builder/full/01a2359c-1e90-71c2-9692-42555ecc09ed"
# Название, которое видит клиент вместо длинной ссылки (меняй как хочешь)
SITE_NAME = "🌐 Открыть мой сайт"

ORDER_PREPAY_STARS = 200   # предоплата в звёздах
ORDER_PREPAY_RUB = 400     # предоплата в рублях
SBP_PHONE = "+7 999 002 2856"
SBP_BANK = "Сбербанк"

REF_DISCOUNT = 10          # скидка (%) другу и тому, кто его пригласил

AI_API_KEY = os.environ.get("YANDEX_API_KEY", "")
AI_FOLDER_ID = os.environ.get("YANDEX_FOLDER_ID", "")

# ВАЖНО: впиши свои реальные цены. Пока список пустой — бот пишет «оценю бесплатно».
# Формат: (название, цена, что входит)
PRICES = [
    # ("🧾 Визитка", "от 0 ₽", "1 страница, адаптив, контакты"),
    # ("🚀 Лендинг", "от 0 ₽", "несколько блоков, форма заявки"),
    # ("🎬 Презентация", "от 0 ₽", "до 15 слайдов"),
]

# Варианты для пошаговой заявки
TYPES = {"card": "🧾 Визитка", "landing": "🚀 Лендинг", "shop": "🛒 Магазин",
         "pres": "🎬 Презентация", "other": "✏️ Другое"}
DEADLINES = {"fast": "⚡ Срочно (1–2 дня)", "week": "📅 В течение недели", "free": "🕐 Не горит"}
BUDGETS = {"b1": "до 3 000 ₽", "b2": "3 000–10 000 ₽", "b3": "от 10 000 ₽", "b0": "Не знаю — подскажите"}

STATUS_LABELS = {"new": "🆕 Новый", "work": "🔧 В работе", "done": "✅ Готов", "cancel": "❌ Закрыт"}

bot = telebot.TeleBot(TOKEN)
BOT_USERNAME = bot.get_me().username

# ==================== ХРАНИЛИЩЕ ====================

LOCK = threading.RLock()


def load(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print("ОШИБКА чтения", path, repr(e))
            try:
                os.replace(path, path + ".broken")  # не затираем повреждённый файл
            except Exception:
                pass
    return default


def save(path, obj):
    # атомарная запись: файл не повредится, если бот упадёт во время сохранения
    with LOCK:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


orders = load("orders_data.json", {"list": []})
users_data = load("users_data.json", {"users": {}})
bans = load("bans_data.json", {"list": {}})
ai_settings = load("ai_data.json", {"users": {}})
reviews = load("reviews_data.json", {"list": []})
REPORT_FILE = "report_data.json"
report_data = load(REPORT_FILE, {"last_report": "", "prev_total": 0})

order_state = {}      # user_id -> {"step", "data", "ts", "nudged", "username"}
review_state = {}     # user_id -> номер заказа, к которому пишут отзыв
pending_broadcast = {}
dev_replies = {o.get("dev_msg_id"): i for i, o in enumerate(orders["list"]) if o.get("dev_msg_id")}


def now_str():
    return datetime.now().strftime("%d.%m.%Y %H:%M")


def register_user(user, ref=None):
    """Возвращает True, если пользователь новый."""
    uid = str(user.id)
    with LOCK:
        if uid in users_data["users"]:
            users_data["users"][uid]["username"] = user.username or ""
            return False
        u = {"name": user.first_name, "username": user.username or "",
             "first_seen": now_str(), "ts": time.time(), "subscribed": True}
        if ref and ref != uid and ref in users_data["users"]:
            u["ref_by"] = ref
        users_data["users"][uid] = u
        save("users_data.json", users_data)
        return True


def is_banned(uid):
    return str(uid) in bans["list"]


def is_ai_on(uid):
    return ai_settings["users"].get(str(uid), True)


def get_order(idx, user_id=None):
    try:
        idx = int(idx)
    except (TypeError, ValueError):
        return None
    if idx < 0 or idx >= len(orders["list"]):
        return None
    o = orders["list"][idx]
    if user_id is not None and o.get("user_id") != user_id:
        return None
    return o


def send_long(chat_id, text, **kw):
    for i in range(0, len(text), 4000):
        bot.send_message(chat_id, text[i:i + 4000], **kw)


def dev_only(message):
    return message.from_user.id == DEV_ID


# ==================== МЕНЮ ====================

MAIN_MENU = ["💼 Заказать сайт", "💰 Цены", "🌐 Портфолио", "⭐ Отзывы", "📋 Как заказать",
             "📦 Мои заказы", "🎁 Пригласить друга", "🤖 ИИ вкл/выкл"]


def main_menu_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("💼 Заказать сайт")
    kb.row("💰 Цены", "🌐 Портфолио")
    kb.row("⭐ Отзывы", "📋 Как заказать")
    kb.row("📦 Мои заказы", "🎁 Пригласить друга")
    kb.row("🤖 ИИ вкл/выкл")
    return kb


def portfolio_kb():
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(SITE_NAME, url=SITE_LINK))
    kb.add(InlineKeyboardButton("💼 Хочу такой же", callback_data="start_order"))
    return kb


def order_cta_kb(text="💼 Оформить заявку"):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text, callback_data="start_order"))
    return kb


def kb_from(options, prefix, per_row=2):
    kb = InlineKeyboardMarkup(row_width=per_row)
    kb.add(*[InlineKeyboardButton(v, callback_data=f"{prefix}_{k}") for k, v in options.items()])
    return kb


# ==================== ТЕКСТЫ ====================

PORTFOLIO_TEXT = (
    "💼 Моё мини-портфолио:\n\n"
    "1. Сайт-витрина с проектами\n👉 <a href=\"" + SITE_LINK + "\">" + SITE_NAME + "</a>\n\n"
    "Что я делаю:\n"
    "• Сайты-визитки и лендинги\n"
    "• Портфолио для новичков\n"
    "• Презентации\n\n"
    "Хочешь такой же? Жми «💼 Заказать сайт»"
)

HOW_TEXT = (
    "📋 Как заказать:\n\n"
    "1. Жми «💼 Заказать сайт»\n"
    "2. Выбери тип, срок и бюджет кнопками (30 секунд)\n"
    "3. Коротко опиши задачу и оставь контакт\n"
    "4. Заявка уходит мне — отвечаю лично здесь же\n\n"
    "Оценка задачи — бесплатно. Правки — бесплатно.\n\n"
    "Предоплата (по желанию, после заявки):\n"
    "• СБП: " + str(ORDER_PREPAY_RUB) + " ₽ на " + SBP_PHONE + " (" + SBP_BANK + ")\n"
    "• Или " + str(ORDER_PREPAY_STARS) + " ⭐ прямо в Telegram\n"
    "Оплатил — работаю над заказом в первую очередь."
)

ORDER_TEMPLATES = [
    ("спасибо", "Спасибо за заявку! Получил, изучу и отвечу в ближайшее время 🙂"),
    ("срок", "Срок зависит от сложности. Обычно простой сайт — 1–2 дня. Скажите тему — назову точнее."),
    ("цена", "Цена зависит от объёма: простая визитка — дешевле, лендинг с разделами — дороже. Напишите тему, и я назову цену."),
    ("примеры", "Примеры моих работ можно посмотреть здесь:\n" + SITE_LINK),
    ("правки", "Правки — бесплатно! Скажите, что изменить, и я поправлю."),
    ("скидка", f"Вы пришли по приглашению — скидка {REF_DISCOUNT}% на заказ 🎁"),
]


def prices_text():
    if not PRICES:
        return ("💰 Цена зависит от задачи: визитка — дешевле, лендинг с разделами — дороже.\n\n"
                "Оценю твою задачу бесплатно и назову точную цену до начала работы. "
                "Жми «💼 Заказать сайт» — это займёт минуту.")
    t = "💰 Прайс:\n\n"
    for title, price, desc in PRICES:
        t += f"{title} — {price}\n   {desc}\n\n"
    t += "Точную цену назову после короткого обсуждения. Оценка бесплатно."
    return t


def reviews_text():
    ok = [r for r in reviews["list"] if r.get("approved")][-5:]
    if not ok:
        return "Пока отзывов нет — ты можешь стать первым 🙂"
    t = "⭐ Отзывы клиентов:\n\n"
    for r in ok:
        t += f"{'⭐' * r.get('rating', 5)} {r['name']}\n«{r['text']}»\n\n"
    return t


# ==================== ИИ-ЧАТ (YandexGPT) ====================

def ai_system_prompt():
    p = ("Ты — Zodyx, дружелюбный помощник в Telegram-боте. Помогаешь принимать заказы "
         "на сайты и презентации. Отвечай кратко (2-5 предложений), по-русски, живо и "
         "по-дружески. Если спрашивают про заказ, цены или сроки — подскажи оформить заявку "
         "через кнопку «Заказать сайт»; оценка задачи бесплатная. "
         "Примеры работ — в разделе «Портфолио» (кнопка в меню); сам ссылки не пиши. Не выдумывай факты о себе, не спорь на острые темы. ")
    if PRICES:
        p += "Прайс: " + "; ".join(f"{a} — {b} ({c})" for a, b, c in PRICES) + ". "
    else:
        p += "Конкретные цены не называй — их обсуждает разработчик индивидуально."
    return p


ai_last = {}
ai_hist = {}   # user_id -> последние сообщения диалога


def ask_ai(user_id, text):
    if not AI_API_KEY or not AI_FOLDER_ID:
        print("ОШИБКА ИИ: не найдены переменные YANDEX_API_KEY или YANDEX_FOLDER_ID")
        return None
    now = time.time()
    if now - ai_last.get(user_id, 0) < 3:
        return "__cooldown__"
    ai_last[user_id] = now
    hist = ai_hist.get(user_id, [])
    try:
        r = requests.post(
            "https://llm.api.cloud.yandex.net/foundationModels/v1/completion",
            headers={"Authorization": "Api-Key " + AI_API_KEY},
            json={
                "modelUri": "gpt://" + AI_FOLDER_ID + "/yandexgpt/latest",
                "completionOptions": {"temperature": 0.6, "maxTokens": 300},
                "messages": [{"role": "system", "text": ai_system_prompt()}] + hist +
                            [{"role": "user", "text": text}]
            },
            timeout=30
        )
        if r.status_code != 200:
            print("ОШИБКА ИИ: код", r.status_code, "| ответ Яндекса:", r.text[:500])
            return None
        answer = r.json()["result"]["alternatives"][0]["message"]["text"]
        ai_hist[user_id] = (hist + [{"role": "user", "text": text},
                                    {"role": "assistant", "text": answer}])[-6:]
        return answer
    except Exception as e:
        print("ОШИБКА ИИ:", repr(e))
        return None


# ==================== БАН (первым, чтобы действовал везде) ====================

@bot.message_handler(func=lambda m: m.from_user is not None and is_banned(m.from_user.id))
def ignore_banned(message):
    pass


@bot.callback_query_handler(func=lambda c: is_banned(c.from_user.id))
def ignore_banned_cb(call):
    bot.answer_callback_query(call.id)


# ==================== ОПЛАТА ЗВЁЗДАМИ ====================

@bot.pre_checkout_query_handler(func=lambda q: True)
def pre_checkout(query):
    bot.answer_pre_checkout_query(query.id, ok=True)


@bot.message_handler(content_types=["successful_payment"])
def successful_payment(message):
    payload = message.successful_payment.invoice_payload
    if not payload.startswith("order_prepay_"):
        return
    o = get_order(payload.split("_", 2)[2])
    if o:
        with LOCK:
            o["paid"] = True
            o["paid_method"] = "звёзды"
            o["paid_amount"] = f"{message.successful_payment.total_amount} ⭐"
            o["paid_date"] = now_str()
            save("orders_data.json", orders)
    bot.reply_to(message, "💰 Предоплата получена! Заказ помечен как оплаченный — берусь в первую очередь.")
    try:
        bot.send_message(DEV_ID, f"💰 ПРЕДОПЛАТА (звёзды)!\n👤 {message.from_user.first_name} (id {message.from_user.id})\n💵 {message.successful_payment.total_amount} ⭐")
    except Exception:
        pass


# ==================== /start, /stop ====================

@bot.message_handler(commands=["start"])
def start(message):
    parts = message.text.split(maxsplit=1)
    ref = parts[1][4:] if len(parts) > 1 and parts[1].startswith("ref_") else None
    is_new = register_user(message.from_user, ref)
    uid = str(message.from_user.id)
    with LOCK:
        users_data["users"][uid]["subscribed"] = True
        save("users_data.json", users_data)
        ref_by = users_data["users"][uid].get("ref_by")
    text = "Привет! Я Zodyx — делаю сайты и презентации 💼\nОценка задачи — бесплатно, правки — бесплатно.\n"
    if is_new and ref_by:
        text += f"\n🎁 Ты пришёл по приглашению — скидка {REF_DISCOUNT}% на первый заказ!\n"
    text += "\nЖми кнопки ниже или просто напиши вопрос — отвечу 🤖"
    bot.send_message(message.chat.id, text, reply_markup=main_menu_kb())
    bot.send_message(message.chat.id, "Хочешь сразу оставить заявку? Это 30 секунд 👇", reply_markup=order_cta_kb())
    if is_new and ref_by:
        try:
            bot.send_message(int(ref_by), f"🎉 По твоей ссылке пришёл {message.from_user.first_name}! "
                                          f"Если он закажет — скидка {REF_DISCOUNT}% будет у вас обоих.")
        except Exception:
            pass


@bot.message_handler(commands=["stop"])
def stop_cmd(message):
    uid = str(message.from_user.id)
    with LOCK:
        if uid in users_data["users"]:
            users_data["users"][uid]["subscribed"] = False
            save("users_data.json", users_data)
    bot.reply_to(message, "🔕 Больше не буду писать первым. Если что — я на месте, жми /start.")


# ==================== АДМИН-КОМАНДЫ ====================

@bot.message_handler(commands=["admin"])
def admin_cmd(message):
    if not dev_only(message):
        return
    bot.reply_to(message, (
        "🛠 Команды разработчика:\n\n"
        "/orders — последние заказы\n"
        "/status N work|done|cancel — сменить статус (клиент получит уведомление)\n"
        "/payok N, /payno N — подтвердить / отклонить оплату СБП\n"
        "/stats — статистика и воронка\n"
        "/users — пользователи\n"
        "/otpl — шаблоны ответов\n"
        "/broadcast текст — рассылка (с подтверждением)\n"
        "/addreview Имя | 5 | Текст — добавить отзыв\n"
        "/revok N — одобрить отзыв клиента\n"
        "/ban, /unban, /bans — баны"
    ))


@bot.message_handler(commands=["users"])
def users_cmd(message):
    if not dev_only(message):
        return
    total = len(users_data["users"])
    text = f"📊 Пользователей: {total}\n💼 Заказов: {len(orders['list'])}\n\nПоследние 10:\n"
    for uid, info in list(users_data["users"].items())[-10:]:
        text += f"• {info['name']} (id {uid}) — с {info['first_seen']}\n"
    bot.reply_to(message, text)


@bot.message_handler(commands=["stats"])
def stats_cmd(message):
    if not dev_only(message):
        return
    users = users_data["users"]
    ol = orders["list"]
    buyers = {o.get("user_id") for o in ol}
    paid = sum(1 for o in ol if o.get("paid"))
    refs = sum(1 for u in users.values() if u.get("ref_by"))
    subs = sum(1 for u in users.values() if u.get("subscribed", True))
    conv = (len(buyers) / len(users) * 100) if users else 0
    by_status = {}
    for o in ol:
        s = o.get("status", "new")
        by_status[s] = by_status.get(s, 0) + 1
    t = (f"📈 Статистика\n\n👥 Пользователей: {len(users)} (подписаны на рассылку: {subs})\n"
         f"🎁 Пришли по рефералке: {refs}\n💼 Заказов: {len(ol)} от {len(buyers)} чел.\n"
         f"📊 Конверсия в заказ: {conv:.1f}%\n💰 Оплачено: {paid}\n\nСтатусы:\n")
    for k, label in STATUS_LABELS.items():
        t += f"{label}: {by_status.get(k, 0)}\n"
    bot.reply_to(message, t)


@bot.message_handler(commands=["orders"])
def orders_cmd(message):
    if not dev_only(message):
        return
    if not orders["list"]:
        bot.reply_to(message, "Заказов пока нет.")
        return
    text = f"💼 Заказы (всего: {len(orders['list'])}):\n\n"
    for i in range(max(0, len(orders["list"]) - 10), len(orders["list"])):
        o = orders["list"][i]
        mark = f" 💰 ОПЛАЧЕН ({o.get('paid_method', '')})" if o.get("paid") else ""
        text += f"№{i + 1} {o['date']} — {o['name']} [{STATUS_LABELS.get(o.get('status', 'new'))}]{mark}\n"
        if o.get("type"):
            text += f"🎯 {o['type']} | ⏱ {o.get('deadline', '—')} | 💵 {o.get('budget', '—')}\n"
        text += f"{o['text']}\n📞 {o.get('contact', 'не указан')}\n"
        if o.get("ref_by"):
            text += f"🎁 Пришёл по рефералке (id {o['ref_by']}) — скидка {REF_DISCOUNT}%\n"
        if o.get("sbp_claim") and not o.get("paid"):
            text += f"❗ Заявил оплату СБП — проверь перевод: /payok {i + 1}\n"
        text += "\n"
    send_long(message.chat.id, text)


@bot.message_handler(commands=["otpl"])
def otpl_cmd(message):
    if not dev_only(message):
        return
    text = "💬 Готовые ответы для клиентов (копируй и вставляй):\n\n"
    for key, tpl in ORDER_TEMPLATES:
        text += f"🔹 {key}:\n«{tpl}»\n\n"
    bot.reply_to(message, text)


@bot.message_handler(commands=["status"])
def status_cmd(message):
    if not dev_only(message):
        return
    parts = message.text.split()
    if len(parts) < 3 or parts[2] not in ("work", "done", "cancel"):
        bot.reply_to(message, "Формат: /status 1 work | done | cancel")
        return
    try:
        num = int(parts[1]) - 1
    except ValueError:
        bot.reply_to(message, "Формат: /status 1 work | done | cancel")
        return
    o = get_order(num)
    if not o:
        bot.reply_to(message, "Такого заказа нет.")
        return
    new = parts[2]
    with LOCK:
        o["status"] = new
        o["replied"] = True
        save("orders_data.json", orders)
    bot.reply_to(message, f"Заказ №{num + 1}: {STATUS_LABELS[new]}")
    try:
        if new == "work":
            bot.send_message(o["user_id"], f"🔧 Начал работу над заказом №{num + 1}! Напишу, как будет готово.")
        elif new == "cancel":
            bot.send_message(o["user_id"], f"Заказ №{num + 1} закрыт. Если что — пиши, возобновим 🙂")
        else:
            kb = InlineKeyboardMarkup(row_width=5)
            kb.add(*[InlineKeyboardButton("⭐" * k if k > 1 else "⭐", callback_data=f"rate_{num}_{k}") for k in range(1, 6)])
            bot.send_message(o["user_id"], f"🎉 Заказ №{num + 1} готов! Спасибо, что выбрали меня.\n\nОцени работу — это очень помогает 👇", reply_markup=kb)
    except Exception:
        bot.send_message(DEV_ID, "Клиент недоступен — уведомление не доставлено.")


@bot.message_handler(commands=["payok"])
def payok_cmd(message):
    if not dev_only(message):
        return
    try:
        num = int(message.text.replace("/payok", "").strip()) - 1
    except ValueError:
        num = -1
    o = get_order(num)
    if not o:
        bot.reply_to(message, "Напиши номер заказа: /payok 1")
        return
    with LOCK:
        o["paid"] = True
        o["paid_method"] = "СБП"
        o["paid_amount"] = f"{ORDER_PREPAY_RUB} ₽"
        o["paid_date"] = now_str()
        save("orders_data.json", orders)
    bot.reply_to(message, f"✅ Заказ №{num + 1} помечен как оплаченный (СБП).")
    try:
        bot.send_message(o["user_id"], "💰 Предоплата подтверждена! Берусь за заказ в первую очередь — напишу, как возьмусь.")
    except Exception:
        pass


@bot.message_handler(commands=["payno"])
def payno_cmd(message):
    if not dev_only(message):
        return
    try:
        num = int(message.text.replace("/payno", "").strip()) - 1
    except ValueError:
        num = -1
    o = get_order(num)
    if not o:
        bot.reply_to(message, "Напиши номер заказа: /payno 1")
        return
    with LOCK:
        o["sbp_claim"] = False
        save("orders_data.json", orders)
    bot.reply_to(message, f"Отметку снял. Заказ №{num + 1} не оплачен.")
    try:
        bot.send_message(o["user_id"], (
            f"Предоплату пока не нашёл 🤔 Проверь сумму ({ORDER_PREPAY_RUB} ₽) и номер ({SBP_PHONE}, {SBP_BANK}).\n"
            "Если передумал — всё нормально, заявка работает без предоплаты."
        ))
    except Exception:
        pass


# ----- отзывы (админ) -----

@bot.message_handler(commands=["addreview"])
def addreview_cmd(message):
    if not dev_only(message):
        return
    parts = [p.strip() for p in message.text.partition(" ")[2].split("|")]
    if len(parts) != 3 or not parts[1].isdigit() or not 1 <= int(parts[1]) <= 5:
        bot.reply_to(message, "Формат: /addreview Имя | 5 | Текст отзыва")
        return
    with LOCK:
        reviews["list"].append({"name": parts[0], "rating": int(parts[1]), "text": parts[2],
                                "date": now_str(), "approved": True})
        save("reviews_data.json", reviews)
    bot.reply_to(message, "✅ Отзыв добавлен — он виден в «⭐ Отзывы».")


@bot.message_handler(commands=["revok"])
def revok_cmd(message):
    if not dev_only(message):
        return
    try:
        n = int(message.text.replace("/revok", "").strip()) - 1
        r = reviews["list"][n] if n >= 0 else None
    except (ValueError, IndexError):
        r = None
    if not r:
        bot.reply_to(message, "Напиши номер отзыва: /revok 1")
        return
    with LOCK:
        r["approved"] = True
        save("reviews_data.json", reviews)
    bot.reply_to(message, "✅ Отзыв опубликован.")


# ----- рассылка -----

def broadcast_targets():
    return [uid for uid, u in users_data["users"].items()
            if u.get("subscribed", True) and not is_banned(uid) and int(uid) != DEV_ID]


@bot.message_handler(commands=["broadcast"])
def broadcast_cmd(message):
    if not dev_only(message):
        return
    text = message.text.partition(" ")[2].strip()
    if not text:
        bot.reply_to(message, "Формат: /broadcast Текст рассылки\nПокажу предпросмотр и спрошу подтверждение.")
        return
    pending_broadcast["text"] = text
    kb = InlineKeyboardMarkup()
    kb.row(InlineKeyboardButton("✅ Отправить", callback_data="bc_ok"),
           InlineKeyboardButton("✖️ Отмена", callback_data="bc_no"))
    bot.send_message(DEV_ID, f"📣 Предпросмотр (получат {len(broadcast_targets())} чел.):\n\n{text}", reply_markup=kb)


def do_broadcast(text):
    unsub_kb = InlineKeyboardMarkup()
    unsub_kb.add(InlineKeyboardButton("💼 Оформить заявку", callback_data="start_order"))
    unsub_kb.add(InlineKeyboardButton("🔕 Не присылать рассылки", callback_data="unsub"))
    ok = fail = 0
    for uid in broadcast_targets():
        try:
            bot.send_message(int(uid), text, reply_markup=unsub_kb)
            ok += 1
        except Exception:
            fail += 1
            with LOCK:
                users_data["users"][uid]["subscribed"] = False
        time.sleep(0.06)
    save("users_data.json", users_data)
    bot.send_message(DEV_ID, f"📣 Рассылка завершена: доставлено {ok}, не доставлено {fail}.")


# ----- баны -----

@bot.message_handler(commands=["ban"])
def ban_cmd(message):
    if not dev_only(message):
        return
    if message.reply_to_message and message.reply_to_message.from_user:
        t = message.reply_to_message.from_user
        if t.is_bot or t.id == DEV_ID:
            return
        tid, tname = t.id, t.first_name
    else:
        try:
            tid = int(message.text.replace("/ban", "", 1).strip().lstrip("id").strip())
        except ValueError:
            bot.reply_to(message, "Как банить: ответь /ban на сообщение нарушителя\nили /ban 123456789 (ID из /users)")
            return
        if tid == DEV_ID:
            bot.reply_to(message, "Себя банить нельзя 🙂")
            return
        tname = users_data["users"].get(str(tid), {}).get("name", "неизвестно")
    uid = str(tid)
    if uid in bans["list"]:
        bot.reply_to(message, f"{tname} (id {uid}) уже забанен.")
        return
    with LOCK:
        bans["list"][uid] = {"name": tname, "date": now_str()}
        save("bans_data.json", bans)
    bot.reply_to(message, f"⛔ {tname} (id {uid}) забанен навсегда.\nРазбанить: /unban {uid}")


@bot.message_handler(commands=["unban"])
def unban_cmd(message):
    if not dev_only(message):
        return
    if message.reply_to_message and message.reply_to_message.from_user:
        tid = message.reply_to_message.from_user.id
    else:
        try:
            tid = int(message.text.replace("/unban", "", 1).strip().lstrip("id").strip())
        except ValueError:
            bot.reply_to(message, "Как разбанить: /unban 123456789\nСписок: /bans")
            return
    uid = str(tid)
    if uid not in bans["list"]:
        bot.reply_to(message, f"id {uid} и не был забанен.")
        return
    with LOCK:
        del bans["list"][uid]
        save("bans_data.json", bans)
    bot.reply_to(message, f"🔊 id {uid} разбанен.")


@bot.message_handler(commands=["bans"])
def bans_cmd(message):
    if not dev_only(message):
        return
    if not bans["list"]:
        bot.reply_to(message, "Забаненных нет. Всё чисто 🙂")
        return
    text = f"⛔ Забаненные ({len(bans['list'])}):\n\n"
    for uid, info in bans["list"].items():
        text += f"• {info['name']} (id {uid}) — с {info['date']}\n  Разбанить: /unban {uid}\n"
    send_long(message.chat.id, text)


# ==================== ПОШАГОВАЯ ЗАЯВКА ====================

def begin_order(user):
    uid = user.id
    register_user(user)
    review_state.pop(uid, None)
    order_state[uid] = {"step": "type", "data": {}, "ts": time.time(), "nudged": False,
                        "username": user.username or ""}
    prompt_step(uid)


def prompt_step(uid):
    st = order_state[uid]
    step = st["step"]
    if step == "type":
        bot.send_message(uid, "Отлично! Что нужно сделать? 👇\n(отменить — напиши «отмена»)",
                         reply_markup=kb_from(TYPES, "otype", 2))
    elif step == "deadline":
        bot.send_message(uid, "Когда нужно? ⏱", reply_markup=kb_from(DEADLINES, "odl", 1))
    elif step == "budget":
        bot.send_message(uid, "Какой бюджет? 💵\nЭто просто ориентир — цену назову после обсуждения.",
                         reply_markup=kb_from(BUDGETS, "obud", 2))
    elif step == "details":
        bot.send_message(uid, "Коротко опиши задачу 📝\nНапример: для кого сайт, какие разделы нужны, есть ли примеры, которые нравятся.\n\nНечего добавить — напиши «-».")
    elif step == "contact":
        kb = None
        if st.get("username"):
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton(f"✅ Использовать @{st['username']}", callback_data="ocontact_me"))
        bot.send_message(uid, "Как с тобой связаться?\nНапиши @юзернейм в Telegram или номер телефона.", reply_markup=kb)


def advance(uid, step, key=None, value=None):
    st = order_state[uid]
    if key:
        st["data"][key] = value
    st["step"] = step
    st["ts"] = time.time()
    st["nudged"] = False
    prompt_step(uid)


def finish_order(uid, user, contact):
    st = order_state.pop(uid, None)
    if not st:
        return
    d = st["data"]
    with LOCK:
        first_order = not any(o.get("user_id") == user.id for o in orders["list"])
        ref_by = users_data["users"].get(str(user.id), {}).get("ref_by")
        orders["list"].append({
            "user_id": user.id, "name": user.first_name, "username": user.username or "",
            "type": d.get("type", "—"), "deadline": d.get("deadline", "—"), "budget": d.get("budget", "—"),
            "text": d.get("text", "—"), "contact": contact,
            "date": now_str(), "ts": time.time(), "status": "new", "dev_msg_id": 0,
            "ref_by": ref_by if first_order else None
        })
        idx = len(orders["list"]) - 1
        save("orders_data.json", orders)

    text = f"📨 Заявка №{idx + 1} принята! Отвечу лично в этом чате.\nПока можешь посмотреть примеры: «🌐 Портфолио»"
    if ref_by and first_order:
        text += f"\n\n🎁 Ты пришёл по приглашению — скидка {REF_DISCOUNT}% на этот заказ. Напомню в ответе."
    bot.send_message(uid, text, reply_markup=main_menu_kb())

    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⭐ Предоплата {ORDER_PREPAY_STARS} ⭐", callback_data=f"paystars_{idx}"))
    kb.add(InlineKeyboardButton(f"💳 СБП {ORDER_PREPAY_RUB} ₽", callback_data=f"paysbp_{idx}"))
    kb.add(InlineKeyboardButton("Позже", callback_data="paylater"))
    bot.send_message(uid, "💰 Предоплата — по желанию. Оплатишь — возьмусь за заказ в первую очередь.\nНе хочешь — заявка всё равно принята.", reply_markup=kb)

    try:
        extra = f"\n🎁 Пришёл от id {ref_by} — скидка {REF_DISCOUNT}% обоим" if ref_by and first_order else ""
        sent = bot.send_message(DEV_ID, (
            f"🔔 НОВЫЙ ЗАКАЗ №{idx + 1}!\n\n"
            f"👤 {user.first_name} (id {user.id})\n"
            f"📞 Контакт: {contact}\n"
            f"🎯 {d.get('type', '—')} | ⏱ {d.get('deadline', '—')} | 💵 {d.get('budget', '—')}\n"
            f"🕐 {now_str()}{extra}\n\n"
            f"{d.get('text', '—')}\n\n"
            f"💬 Ответить: reply на это сообщение.\n"
            f"Статус: /status {idx + 1} work"
        ))
        with LOCK:
            orders["list"][idx]["dev_msg_id"] = sent.message_id
            save("orders_data.json", orders)
        dev_replies[sent.message_id] = idx
    except Exception:
        pass

    if ref_by and first_order:
        try:
            bot.send_message(int(ref_by), f"🎉 Твой друг оформил заказ! Скидка {REF_DISCOUNT}% на твой следующий заказ — просто напомни мне.")
        except Exception:
            pass


# ----- callbacks заявки -----

@bot.callback_query_handler(func=lambda c: c.data == "start_order")
def cb_start_order(call):
    bot.answer_callback_query(call.id)
    begin_order(call.from_user)


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith(("otype_", "odl_", "obud_")))
def cb_order_steps(call):
    bot.answer_callback_query(call.id)
    uid = call.from_user.id
    st = order_state.get(uid)
    if not st:
        begin_order(call.from_user)
        return
    prefix, _, key = call.data.partition("_")
    if prefix == "otype" and key in TYPES:
        advance(uid, "deadline", "type", TYPES[key])
    elif prefix == "odl" and key in DEADLINES:
        advance(uid, "budget", "deadline", DEADLINES[key])
    elif prefix == "obud" and key in BUDGETS:
        advance(uid, "details", "budget", BUDGETS[key])


@bot.callback_query_handler(func=lambda c: c.data == "ocontact_me")
def cb_contact_me(call):
    bot.answer_callback_query(call.id)
    uid = call.from_user.id
    st = order_state.get(uid)
    if st and st["step"] == "contact" and call.from_user.username:
        finish_order(uid, call.from_user, "@" + call.from_user.username)


@bot.callback_query_handler(func=lambda c: c.data in ("oresume", "ocancel"))
def cb_resume(call):
    bot.answer_callback_query(call.id)
    uid = call.from_user.id
    if call.data == "ocancel":
        order_state.pop(uid, None)
        bot.send_message(uid, "Ок, отменил 🙂 Если передумаешь — жми «💼 Заказать сайт».")
    elif uid in order_state:
        order_state[uid]["ts"] = time.time()
        prompt_step(uid)
    else:
        begin_order(call.from_user)


# ----- оплата -----

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("paystars_"))
def cb_pay_stars(call):
    o = get_order(call.data.split("_")[1], call.from_user.id)
    if not o:
        bot.answer_callback_query(call.id)
        return
    if o.get("paid"):
        bot.answer_callback_query(call.id, "Заказ уже оплачен 🙂")
        return
    bot.answer_callback_query(call.id)
    try:
        bot.send_invoice(
            call.from_user.id,
            title="Предоплата за заказ",
            description="Предоплата за заказ сайта",
            invoice_payload=f"order_prepay_{call.data.split('_')[1]}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="Предоплата за заказ", amount=ORDER_PREPAY_STARS)]
        )
    except Exception as e:
        print("ОШИБКА счёта:", repr(e))
        bot.send_message(call.from_user.id, "Не получилось выставить счёт 😕 Попробуй СБП или напиши мне.")


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("paysbp_"))
def cb_pay_sbp(call):
    idx = call.data.split("_")[1]
    o = get_order(idx, call.from_user.id)
    if not o:
        bot.answer_callback_query(call.id)
        return
    bot.answer_callback_query(call.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("💳 Я оплатил (СБП)", callback_data=f"sbp_paid_{idx}"))
    bot.send_message(call.from_user.id, (
        f"💳 Перевод по СБП:\n\nСумма: {ORDER_PREPAY_RUB} ₽\nБанк: {SBP_BANK}\nНомер: {SBP_PHONE}\n\n"
        "Переведи в приложении банка и нажми кнопку 👇"
    ), reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "paylater")
def cb_pay_later(call):
    bot.answer_callback_query(call.id, "Хорошо, заявка принята и так 🙂")


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("sbp_paid_"))
def sbp_paid_cb(call):
    idx = call.data.split("_")[2]
    o = get_order(idx, call.from_user.id)
    if not o:
        bot.answer_callback_query(call.id)
        return
    if o.get("sbp_claim") or o.get("paid"):
        bot.answer_callback_query(call.id, "Заявка уже отправлена, ждём проверки 🙂")
        return
    with LOCK:
        o["sbp_claim"] = True
        save("orders_data.json", orders)
    bot.answer_callback_query(call.id, "Отметил! Ждём проверки 🙂")
    bot.send_message(call.message.chat.id, "❗ Принял! Проверю перевод и напишу подтверждение.")
    try:
        bot.send_message(DEV_ID, (
            f"❗ ЗАЯВИЛ ОПЛАТУ ПО СБП!\n\n"
            f"👤 {o['name']} (id {o['user_id']})\n"
            f"💼 Заказ №{int(idx) + 1}\n"
            f"💵 Сумма: {ORDER_PREPAY_RUB} ₽\n\n"
            f"Подтвердить: /payok {int(idx) + 1}\n"
            f"Отклонить: /payno {int(idx) + 1}"
        ))
    except Exception:
        pass


# ----- оценка и отзывы -----

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("rate_"))
def cb_rate(call):
    try:
        _, idx, k = call.data.split("_")
        k = int(k)
    except ValueError:
        bot.answer_callback_query(call.id)
        return
    o = get_order(idx, call.from_user.id)
    if not o or not 1 <= k <= 5:
        bot.answer_callback_query(call.id)
        return
    if o.get("rating"):
        bot.answer_callback_query(call.id, "Ты уже оценил 🙂")
        return
    with LOCK:
        o["rating"] = k
        save("orders_data.json", orders)
    bot.answer_callback_query(call.id, "Спасибо!")
    review_state[call.from_user.id] = int(idx)
    if k >= 4:
        bot.send_message(call.from_user.id, "Спасибо! 🙌 Напиши пару слов отзыва — покажу его в разделе «⭐ Отзывы» (или «-», чтобы пропустить).")
    else:
        bot.send_message(call.from_user.id, "Спасибо за честность. Что не так? Напиши — я исправлю 🙏 (или «-», чтобы пропустить).")
    try:
        bot.send_message(DEV_ID, f"⭐ Оценка заказа №{int(idx) + 1}: {k}/5 от {o['name']}")
    except Exception:
        pass


# ----- рассылка/отписка -----

@bot.callback_query_handler(func=lambda c: c.data == "unsub")
def cb_unsub(call):
    uid = str(call.from_user.id)
    with LOCK:
        if uid in users_data["users"]:
            users_data["users"][uid]["subscribed"] = False
            save("users_data.json", users_data)
    bot.answer_callback_query(call.id, "Готово, больше не пишу первым 🙂")


@bot.callback_query_handler(func=lambda c: c.data in ("bc_ok", "bc_no"))
def cb_broadcast(call):
    if call.from_user.id != DEV_ID:
        bot.answer_callback_query(call.id)
        return
    text = pending_broadcast.pop("text", None)
    bot.answer_callback_query(call.id)
    if call.data == "bc_no" or not text:
        bot.send_message(DEV_ID, "Рассылка отменена.")
        return
    bot.send_message(DEV_ID, "📣 Отправляю…")
    threading.Thread(target=do_broadcast, args=(text,), daemon=True).start()


# ==================== ОТВЕТ КЛИЕНТУ (reply разработчика) ====================

@bot.message_handler(func=lambda m: m.from_user.id == DEV_ID and m.chat.type == "private" and m.reply_to_message is not None and not (m.text or "").startswith("/"))
def dev_reply_to_client(message):
    idx = dev_replies.get(message.reply_to_message.message_id)
    o = get_order(idx) if idx is not None else None
    if not o:
        return
    try:
        bot.send_message(o["user_id"], f"💬 Ответ разработчика:\n\n{message.text}")
        with LOCK:
            o["replied"] = True
            save("orders_data.json", orders)
        bot.reply_to(message, "✅ Отправлено клиенту!")
    except Exception:
        bot.reply_to(message, "Не вышло — возможно, клиент заблокировал бота.")


# ==================== КНОПКИ МЕНЮ ====================

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text in MAIN_MENU)
def menu_buttons(message):
    uid = message.from_user.id
    order_state.pop(uid, None)
    review_state.pop(uid, None)
    register_user(message.from_user)
    t = message.text
    if t == "💼 Заказать сайт":
        begin_order(message.from_user)
    elif t == "💰 Цены":
        bot.send_message(uid, prices_text(), reply_markup=order_cta_kb("💼 Узнать цену для моей задачи"))
    elif t == "🌐 Портфолио":
        bot.send_message(uid, PORTFOLIO_TEXT, parse_mode="HTML", reply_markup=portfolio_kb(),
                         disable_web_page_preview=True)
    elif t == "⭐ Отзывы":
        bot.send_message(uid, reviews_text(), reply_markup=order_cta_kb())
    elif t == "📋 Как заказать":
        bot.reply_to(message, HOW_TEXT)
    elif t == "📦 Мои заказы":
        mine = [(i, o) for i, o in enumerate(orders["list"]) if o.get("user_id") == uid]
        if not mine:
            bot.send_message(uid, "У тебя пока нет заказов. Оформим первый? 🙂", reply_markup=order_cta_kb())
        else:
            text = "📦 Твои заказы:\n\n"
            for i, o in mine[-5:]:
                pay = " 💰 оплачен" if o.get("paid") else ""
                text += f"№{i + 1} от {o['date']} — {STATUS_LABELS.get(o.get('status', 'new'))}{pay}\n"
            bot.send_message(uid, text)
    elif t == "🎁 Пригласить друга":
        link = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("📤 Отправить другу", url="https://t.me/share/url?url=" + quote(link) + "&text=" + quote("Нашёл разработчика сайтов и презентаций — смотри 👇")))
        bot.send_message(uid, (
            f"🎁 Приведи друга — получите скидку {REF_DISCOUNT}% оба, когда он оформит заказ.\n\n"
            f"Твоя ссылка:\n{link}"
        ), reply_markup=kb)
    elif t == "🤖 ИИ вкл/выкл":
        key = str(uid)
        with LOCK:
            on = is_ai_on(uid)
            ai_settings["users"][key] = not on
            save("ai_data.json", ai_settings)
        if on:
            bot.reply_to(message, "🤖 ИИ выключен. Теперь я не отвечаю на обычные сообщения — только на кнопки.\nВключить обратно: та же кнопка.")
        else:
            bot.reply_to(message, "🤖 ИИ включён! Пиши мне что угодно — отвечу 🙂")


# ==================== ТЕКСТОВЫЕ ШАГИ ЗАЯВКИ И ОТЗЫВА ====================

def _plain_text(m):
    return m.chat.type == "private" and m.text and not m.text.startswith("/") and m.text not in MAIN_MENU


@bot.message_handler(func=lambda m: _plain_text(m) and m.from_user.id in order_state)
def order_text_step(message):
    uid = message.from_user.id
    text = message.text.strip()
    if text.lower() in ("отмена", "cancel"):
        order_state.pop(uid, None)
        bot.reply_to(message, "Отменил 🙂 Если передумаешь — снова жми «💼 Заказать сайт».")
        return
    step = order_state[uid]["step"]
    if step == "details":
        advance(uid, "contact", "text", text[:1500] if text != "-" else "—")
    elif step == "contact":
        finish_order(uid, message.from_user, text[:200])
    else:
        bot.reply_to(message, "Выбери вариант кнопкой выше 👆 или напиши «отмена».")


@bot.message_handler(func=lambda m: _plain_text(m) and m.from_user.id in review_state)
def review_text_step(message):
    uid = message.from_user.id
    idx = review_state.pop(uid)
    text = message.text.strip()
    if text == "-":
        bot.reply_to(message, "Хорошо, спасибо! Обращайся ещё 🙌")
        return
    o = get_order(idx) or {}
    with LOCK:
        reviews["list"].append({"name": message.from_user.first_name, "rating": o.get("rating", 5),
                                "text": text[:500], "date": now_str(), "approved": False})
        n = len(reviews["list"])
        save("reviews_data.json", reviews)
    bot.reply_to(message, "Спасибо за отзыв! 🙏")
    try:
        bot.send_message(DEV_ID, f"📝 Новый отзыв №{n} ({o.get('rating', '?')}/5) от {message.from_user.first_name}:\n\n{text}\n\nОпубликовать: /revok {n}")
    except Exception:
        pass


# ==================== ИИ-ЧАТ: обычные сообщения ====================

SALES_WORDS = ("сайт", "цен", "стоит", "заказ", "срок", "презент", "лендинг", "визитк", "магазин", "сколько", "сделать")


@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text and not m.text.startswith("/"))
def ai_chat(message):
    if not is_ai_on(message.from_user.id):
        return
    text = message.text.strip()
    if not text:
        return
    register_user(message.from_user)
    bot.send_chat_action(message.chat.id, "typing")
    answer = ask_ai(message.from_user.id, text)
    if answer == "__cooldown__":
        return
    if answer is None:
        bot.reply_to(message, "🤖 ИИ сейчас недоступен, но заказы работают!", reply_markup=order_cta_kb("💼 Заказать сайт"))
        return
    if len(answer) > 3500:
        answer = answer[:3500] + "…"
    kb = order_cta_kb() if any(w in text.lower() for w in SALES_WORDS) else None
    bot.reply_to(message, answer, reply_markup=kb)


# ==================== ФОНОВЫЕ ЗАДАЧИ ====================

def run_nudges():
    now = time.time()

    # 1) недооформленные заявки: один раз напомнить через 30 минут
    for uid, st in list(order_state.items()):
        age = now - st["ts"]
        if age > 86400:
            order_state.pop(uid, None)
        elif age > 1800 and not st["nudged"]:
            st["nudged"] = True
            kb = InlineKeyboardMarkup()
            kb.row(InlineKeyboardButton("▶️ Продолжить", callback_data="oresume"),
                   InlineKeyboardButton("✖️ Отмена", callback_data="ocancel"))
            try:
                bot.send_message(uid, "Ты почти оформил заявку 🙂 Продолжим с того же места?", reply_markup=kb)
            except Exception:
                order_state.pop(uid, None)

    # 2) один раз «догнать» тех, кто зашёл >24ч назад и так и не заказал
    ordered = {o.get("user_id") for o in orders["list"]}
    changed = False
    for uid, u in list(users_data["users"].items()):
        if (u.get("subscribed", True) and not u.get("nudged") and u.get("ts") and now - u["ts"] > 86400
                and int(uid) not in ordered and int(uid) != DEV_ID and not is_banned(uid)
                and int(uid) not in order_state):
            u["nudged"] = True
            changed = True
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("💼 Оформить заявку", callback_data="start_order"))
            kb.add(InlineKeyboardButton("🔕 Не писать мне", callback_data="unsub"))
            try:
                bot.send_message(int(uid), (
                    f"👋 Привет, {u.get('name', '')}! Если ещё думаешь про сайт или презентацию — "
                    "оценю твою задачу бесплатно и назову цену. Это займёт минуту."), reply_markup=kb)
            except Exception:
                u["subscribed"] = False
            time.sleep(0.06)
    if changed:
        save("users_data.json", users_data)

    # 3) напомнить разработчику о заказах без ответа более 2 часов
    for i, o in enumerate(orders["list"]):
        if (o.get("status", "new") == "new" and not o.get("replied") and not o.get("dev_remind")
                and o.get("ts") and now - o["ts"] > 7200):
            o["dev_remind"] = True
            save("orders_data.json", orders)
            try:
                bot.send_message(DEV_ID, f"⏰ Заказ №{i + 1} от {o['name']} ждёт ответа больше 2 часов. Ответь reply на уведомление.")
            except Exception:
                pass


def send_daily_report():
    today = datetime.now().strftime("%Y-%m-%d")
    if report_data.get("last_report") == today or datetime.now().hour < 21:
        return
    total = len(users_data["users"])
    new_users = total - report_data.get("prev_total", 0)
    today_str = datetime.now().strftime("%d.%m.%Y")
    new_orders = sum(1 for o in orders["list"] if o["date"].startswith(today_str))
    paid_today = sum(1 for o in orders["list"] if o.get("paid_date", "").startswith(today_str))
    try:
        bot.send_message(DEV_ID, (
            f"📈 Отчёт за {today_str}:\n\n"
            f"👥 Новых пользователей: {new_users}\n"
            f"🌍 Всего: {total}\n"
            f"💼 Новых заказов: {new_orders}\n"
            f"💰 Оплат за день: {paid_today}"
        ))
    except Exception:
        pass
    report_data["last_report"] = today
    report_data["prev_total"] = total
    save(REPORT_FILE, report_data)


def background_loop():
    while True:
        try:
            run_nudges()
        except Exception as e:
            print("ОШИБКА nudges:", repr(e))
        try:
            send_daily_report()
        except Exception as e:
            print("ОШИБКА отчёта:", repr(e))
        time.sleep(300)


threading.Thread(target=background_loop, daemon=True).start()

print("Zodyx на связи! 💼 | Ключ ИИ:", "есть" if AI_API_KEY else "НЕ НАЙДЕН",
      "| Каталог ИИ:", "есть" if AI_FOLDER_ID else "НЕ НАЙДЕН")
bot.infinity_polling()
