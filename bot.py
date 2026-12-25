import telebot
import json
import os
import re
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

# ===== Продажа звёзд (оплата переводом по СБП, звёзды отправляешь ты вручную) =====
# ВПИШИ СВОИ ПАКЕТЫ: (сколько звёзд, цена в ₽). Пока список пустой — раздел покажет «скоро».
STAR_PACKS = [
    # (50, 0),
    # (100, 0),
    # (500, 0),
]
SBP_PHONE = "+7 999 002 2856"
SBP_BANK = "Сбербанк"
# Где ты покупаешь звёзды для клиентов — кнопка в уведомлении о заявке откроет этого бота
STAR_SUPPLIER_URL = "https://t.me/mops"
FRAGMENT_URL = "https://fragment.com/stars"   # покупка звёзд за TON, можно сразу на чужой @юзернейм

# Оплата картой через Telegram Payments (токен из @BotFather → Payments, например ЮKassa)
PAY_PROVIDER_TOKEN = os.environ.get("PAY_PROVIDER_TOKEN", "")
# Если в ЮKassa включены чеки (54-ФЗ): поставь PAY_RECEIPT=1 и коды под свою систему налогообложения
PAY_RECEIPT = os.environ.get("PAY_RECEIPT", "0") == "1"
PAY_VAT_CODE = int(os.environ.get("PAY_VAT_CODE", "1"))          # 1 = без НДС
PAY_TAX_SYSTEM = int(os.environ.get("PAY_TAX_SYSTEM", "1"))      # 1 = общая, 2 = УСН доход, 3 = УСН доход-расход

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
             "📦 Мои заказы", "🎁 Пригласить друга", "⭐ Купить звёзды", "🤖 ИИ вкл/выкл"]


def main_menu_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("💼 Заказать сайт")
    kb.row("💰 Цены", "🌐 Портфолио")
    kb.row("⭐ Отзывы", "📋 Как заказать")
    kb.row("📦 Мои заказы", "🎁 Пригласить друга")
    kb.row("⭐ Купить звёзды", "🤖 ИИ вкл/выкл")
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
    "Оценка задачи — бесплатно. Правки — бесплатно."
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
        "/stats — статистика и воронка\n"
        "/users — пользователи\n"
        "/otpl — шаблоны ответов\n"
        "/broadcast текст — рассылка (с подтверждением)\n"
        "/addreview Имя | 5 | Текст — добавить отзыв\n"
        "/revok N — одобрить отзыв клиента\n"
        "/setpacks 50=90 100=170 — задать пакеты звёзд (звёзды=цена в ₽), /setpacks clear — убрать\n"
        "/stars — заявки на покупку звёзд\n"
        "/fragreset N — разрешить повторную автопокупку после ошибки (сначала проверь кошелёк!)\n"
        "/starok N — оплата звёзд подтверждена, /stardone N — звёзды отправлены, /starno N — оплата не найдена\n"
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
    refs = sum(1 for u in users.values() if u.get("ref_by"))
    subs = sum(1 for u in users.values() if u.get("subscribed", True))
    conv = (len(buyers) / len(users) * 100) if users else 0
    by_status = {}
    for o in ol:
        s = o.get("status", "new")
        by_status[s] = by_status.get(s, 0) + 1
    t = (f"📈 Статистика\n\n👥 Пользователей: {len(users)} (подписаны на рассылку: {subs})\n"
         f"🎁 Пришли по рефералке: {refs}\n💼 Заказов: {len(ol)} от {len(buyers)} чел.\n"
         f"📊 Конверсия в заказ: {conv:.1f}%\n\nСтатусы:\n")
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
        text += f"№{i + 1} {o['date']} — {o['name']} [{STATUS_LABELS.get(o.get('status', 'new'))}]\n"
        if o.get("type"):
            text += f"🎯 {o['type']} | ⏱ {o.get('deadline', '—')} | 💵 {o.get('budget', '—')}\n"
        text += f"{o['text']}\n📞 {o.get('contact', 'не указан')}\n"
        if o.get("ref_by"):
            text += f"🎁 Пришёл по рефералке (id {o['ref_by']}) — скидка {REF_DISCOUNT}%\n"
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
    stars_state.pop(uid, None)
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
                text += f"№{i + 1} от {o['date']} — {STATUS_LABELS.get(o.get('status', 'new'))}\n"
            bot.send_message(uid, text)
    elif t == "🎁 Пригласить друга":
        link = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("📤 Отправить другу", url="https://t.me/share/url?url=" + quote(link) + "&text=" + quote("Нашёл разработчика сайтов и презентаций — смотри 👇")))
        bot.send_message(uid, (
            f"🎁 Приведи друга — получите скидку {REF_DISCOUNT}% оба, когда он оформит заказ.\n\n"
            f"Твоя ссылка:\n{link}"
        ), reply_markup=kb)
    elif t == "⭐ Купить звёзды":
        show_star_packs(uid)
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


# ==================== ПОКУПКА ЗВЁЗД (СБП, выдача вручную) ====================

star_orders = load("star_orders_data.json", {"list": []})
stars_state = {}   # user_id -> {"pack": (звёзды, рубли)}

_saved_packs = load("star_packs.json", None)
if _saved_packs:
    STAR_PACKS[:] = [tuple(x) for x in _saved_packs]   # пакеты, заданные командой /setpacks

STAR_STATUS = {"wait": "⏳ ждёт оплаты", "claim": "❗ заявил оплату", "paid": "💰 оплата подтверждена",
               "done": "✅ звёзды отправлены", "no": "❌ оплата не найдена"}


# ----- автопокупка на Fragment (необязательно) -----
# Включается, только если заданы обе переменные окружения. Используй ОТДЕЛЬНЫЙ кошелёк с небольшой суммой.
FRAGMENT_SEED = os.environ.get("FRAGMENT_SEED", "")          # seed-фраза TON-кошелька (24 слова)
FRAGMENT_COOKIES = os.environ.get("FRAGMENT_COOKIES", "")    # cookies Fragment в формате JSON
FRAGMENT_MAX_STARS = int(os.environ.get("FRAGMENT_MAX_STARS", "500"))   # лимит одной покупки
FRAGMENT_ENABLED = bool(FRAGMENT_SEED and FRAGMENT_COOKIES)
fragment_lock = threading.Lock()


def star_supplier_kb(idx=None):
    kb = InlineKeyboardMarkup()
    if FRAGMENT_ENABLED and idx is not None:
        kb.add(InlineKeyboardButton("⚡ Купить автоматически (Fragment)", callback_data=f"fbuy_{idx}"))
    kb.add(InlineKeyboardButton("🛒 Купить на Fragment", url=FRAGMENT_URL))
    kb.add(InlineKeyboardButton("🛒 Купить в @mops", url=STAR_SUPPLIER_URL))
    return kb


def show_star_packs(uid):
    if not STAR_PACKS:
        bot.send_message(uid, "⭐ Покупка звёзд скоро заработает. Загляни позже 🙂")
        return
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(*[InlineKeyboardButton(f"⭐ {n} — {rub} ₽", callback_data=f"spack_{i}")
             for i, (n, rub) in enumerate(STAR_PACKS)])
    bot.send_message(uid, "⭐ Купить звёзды Telegram\nВыбери пакет, оплати переводом по СБП — я отправлю звёзды на твой аккаунт.",
                     reply_markup=kb)


def create_star_order(user, target):
    st = stars_state.pop(user.id, None)
    if not st:
        return
    n, rub = st["pack"]
    with LOCK:
        star_orders["list"].append({"user_id": user.id, "name": user.first_name, "stars": n, "rub": rub,
                                    "target": target, "date": now_str(), "ts": time.time(), "status": "wait"})
        idx = len(star_orders["list"]) - 1
        save("star_orders_data.json", star_orders)
    kb = InlineKeyboardMarkup()
    if PAY_PROVIDER_TOKEN:
        kb.add(InlineKeyboardButton(f"💳 Оплатить картой {rub} ₽", callback_data=f"scard_{idx}"))
    kb.add(InlineKeyboardButton("✅ Я оплатил по СБП", callback_data=f"spaid_{idx}"))
    bot.send_message(user.id, (
        f"💳 Оплата заказа звёзд.\n\nПеревод по СБП:\nСумма: {rub} ₽\nБанк: {SBP_BANK}\nНомер: {SBP_PHONE}\n"
        f"Комментарий к переводу (если банк позволяет): ЗВЁЗДЫ-{idx + 1}\n\n"
        f"Получишь: ⭐ {n} на {target}\n\nМожно оплатить картой (кнопка ниже) или переводом по СБП — "
        f"тогда после перевода нажми «Я оплатил по СБП» 👇"), reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("spack_"))
def cb_star_pack(call):
    bot.answer_callback_query(call.id)
    try:
        i = int(call.data.split("_")[1])
        n, rub = STAR_PACKS[i] if i >= 0 else (None, None)
    except (ValueError, IndexError, TypeError):
        return
    if not n:
        return
    uid = call.from_user.id
    stars_state[uid] = {"pack": (n, rub)}
    kb = None
    if call.from_user.username:
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton(f"✅ На мой @{call.from_user.username}", callback_data="suser_me"))
    bot.send_message(uid, f"Пакет: ⭐ {n} за {rub} ₽.\nНапиши @юзернейм аккаунта, куда отправить звёзды (или «отмена»).",
                     reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "suser_me")
def cb_star_me(call):
    bot.answer_callback_query(call.id)
    if call.from_user.id in stars_state and call.from_user.username:
        create_star_order(call.from_user, "@" + call.from_user.username)


@bot.message_handler(func=lambda m: _plain_text(m) and m.from_user.id in stars_state)
def star_username_step(message):
    uid = message.from_user.id
    text = message.text.strip()
    if text.lower() in ("отмена", "cancel"):
        stars_state.pop(uid, None)
        bot.reply_to(message, "Отменил 🙂")
        return
    target = text if text.startswith("@") else "@" + text
    if not re.fullmatch(r"@[A-Za-z0-9_]{5,32}", target):
        bot.reply_to(message, "Не похоже на юзернейм. Напиши в формате @username (или «отмена»).")
        return
    create_star_order(message.from_user, target)


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("spaid_"))
def cb_star_paid(call):
    try:
        idx = int(call.data.split("_")[1])
        o = star_orders["list"][idx] if idx >= 0 else None
    except (ValueError, IndexError):
        o = None
    if not o or o["user_id"] != call.from_user.id:
        bot.answer_callback_query(call.id)
        return
    if o["status"] != "wait":
        bot.answer_callback_query(call.id, "Уже отправлено на проверку 🙂")
        return
    with LOCK:
        o["status"] = "claim"
        save("star_orders_data.json", star_orders)
    bot.answer_callback_query(call.id, "Отметил! Проверяю 🙂")
    bot.send_message(call.from_user.id, "❗ Принял! Проверю перевод и напишу, как только отправлю звёзды.")
    try:
        bot.send_message(DEV_ID, (
            f"⭐ ЗАЯВКА НА ЗВЁЗДЫ №{idx + 1}\n\n👤 {o['name']} (id {o['user_id']})\n"
            f"⭐ {o['stars']} → {o['target']}\n💵 {o['rub']} ₽ (комментарий: ЗВЁЗДЫ-{idx + 1})\n\n"
            f"Оплата пришла: /starok {idx + 1}\nНе нашёл: /starno {idx + 1}"), reply_markup=star_supplier_kb())
    except Exception:
        pass


def _star_order_of(call_data_part, user_id):
    try:
        idx = int(call_data_part)
        o = star_orders["list"][idx] if idx >= 0 else None
    except (ValueError, IndexError):
        return None, None
    if not o or o["user_id"] != user_id:
        return None, None
    return idx, o


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("scard_"))
def cb_star_card(call):
    idx, o = _star_order_of(call.data.split("_")[1], call.from_user.id)
    if o is None or not PAY_PROVIDER_TOKEN:
        bot.answer_callback_query(call.id)
        return
    if o["status"] not in ("wait", "claim"):
        bot.answer_callback_query(call.id, "Эта заявка уже оплачена 🙂")
        return
    bot.answer_callback_query(call.id)
    extra = {}
    if PAY_RECEIPT:
        extra = dict(need_email=True, send_email_to_provider=True, provider_data=json.dumps({"receipt": {
            "tax_system_code": PAY_TAX_SYSTEM,
            "items": [{"description": f"Звёзды Telegram x{o['stars']}"[:128], "quantity": "1.00",
                       "amount": {"value": f"{o['rub']:.2f}", "currency": "RUB"}, "vat_code": PAY_VAT_CODE}]}}))
    try:
        bot.send_invoice(
            call.from_user.id,
            title=f"⭐ {o['stars']} звёзд",
            description=f"Звёзды Telegram ({o['stars']} шт.) на {o['target']}",
            invoice_payload=f"stars_{idx}",
            provider_token=PAY_PROVIDER_TOKEN,
            currency="RUB",
            prices=[LabeledPrice(label=f"{o['stars']} звёзд", amount=int(round(o["rub"] * 100)))],
            **extra
        )
    except Exception as e:
        print("ОШИБКА счёта (карта):", repr(e))
        try:
            bot.send_message(DEV_ID, f"⚠️ Не удалось выставить счёт картой: {e!r}")
        except Exception:
            pass
        bot.send_message(call.from_user.id, "Не получилось выставить счёт картой 😕 Оплати переводом по СБП или напиши мне.")


@bot.pre_checkout_query_handler(func=lambda q: True)
def pre_checkout(query):
    payload = query.invoice_payload or ""
    ok = False
    if payload.startswith("stars_"):
        try:
            idx = int(payload.split("_")[1])
            ok = idx >= 0 and star_orders["list"][idx]["status"] in ("wait", "claim")
        except (ValueError, IndexError):
            ok = False
    if ok:
        bot.answer_pre_checkout_query(query.id, ok=True)
    else:
        bot.answer_pre_checkout_query(query.id, ok=False,
                                      error_message="Заявка уже оплачена или закрыта. Оформи новую в разделе «Купить звёзды».")


@bot.message_handler(content_types=["successful_payment"])
def successful_payment(message):
    sp = message.successful_payment
    if not sp.invoice_payload.startswith("stars_"):
        return
    try:
        idx = int(sp.invoice_payload.split("_")[1])
        o = star_orders["list"][idx]
    except (ValueError, IndexError):
        return
    with LOCK:
        o["status"] = "paid"
        o["paid_method"] = "карта"
        o["paid_amount"] = f"{sp.total_amount / 100:.0f} ₽"
        o["paid_date"] = now_str()
        save("star_orders_data.json", star_orders)
    bot.send_message(message.chat.id, f"💰 Оплата получена! Отправляю ⭐ {o['stars']} на {o['target']} — напишу, когда будет готово.")
    try:
        bot.send_message(DEV_ID, (
            f"💰 ОПЛАТА КАРТОЙ — заявка на звёзды №{idx + 1}\n\n👤 {o['name']} (id {o['user_id']})\n"
            f"⭐ {o['stars']} → {o['target']}\n💵 {sp.total_amount / 100:.0f} ₽\n\n"
            f"Отправь звёзды, затем: /stardone {idx + 1}"), reply_markup=star_supplier_kb(idx))
    except Exception:
        pass


@bot.message_handler(commands=["setpacks"])
def setpacks_cmd(message):
    if not dev_only(message):
        return
    arg = message.text.partition(" ")[2].strip()
    usage = ("Формат: /setpacks 50=90 100=170 500=800\n(звёзды=цена в ₽, через пробел)\n"
             "Убрать все пакеты: /setpacks clear")
    cur = ", ".join(f"⭐{n}={rub}₽" for n, rub in STAR_PACKS) or "не заданы"
    if not arg:
        bot.reply_to(message, f"Сейчас пакеты: {cur}\n\n{usage}")
        return
    if arg.lower() == "clear":
        STAR_PACKS[:] = []
        save("star_packs.json", [])
        bot.reply_to(message, "Пакеты убраны — раздел покажет «скоро».")
        return
    packs = []
    try:
        for part in arg.split():
            n, rub = part.split("=")
            n, rub = int(n), float(rub.replace(",", "."))
            if n <= 0 or rub <= 0:
                raise ValueError
            packs.append((n, int(rub) if rub == int(rub) else rub))
    except ValueError:
        bot.reply_to(message, "Не понял формат 🤔\n" + usage)
        return
    if len(packs) > 12:
        bot.reply_to(message, "Слишком много пакетов — максимум 12.")
        return
    STAR_PACKS[:] = packs
    save("star_packs.json", [list(x) for x in packs])
    bot.reply_to(message, "✅ Пакеты сохранены: " + ", ".join(f"⭐{n}={rub}₽" for n, rub in packs) +
                 "\nПроверь раздел «⭐ Купить звёзды».")


def _star_arg(message):
    try:
        n = int(message.text.split()[1]) - 1
    except (IndexError, ValueError):
        return None, None
    if n < 0 or n >= len(star_orders["list"]):
        return None, None
    return n, star_orders["list"][n]


def _fragment_buy(idx):
    o = star_orders["list"][idx]
    with fragment_lock:
        try:
            from FragmentAPI import FragmentClient   # pip install fragment-api-py==5.0.1
            client = FragmentClient(seed=FRAGMENT_SEED, cookies=json.loads(FRAGMENT_COOKIES))
            result = client.purchase_stars(o["target"], int(o["stars"]), payment_method="ton")
            state = "sent"
            text = (f"✅ Fragment принял покупку: ⭐ {o['stars']} → {o['target']}\n"
                    f"Ответ: {repr(result)[:300]}\n\n"
                    f"Проверь кошелёк/Fragment и напиши /stardone {idx + 1}, чтобы уведомить клиента.")
        except Exception as e:
            state = "error"
            text = (f"⚠️ Ошибка автопокупки заявки №{idx + 1}: {e!r}\n\n"
                    f"ПЕРЕД повтором проверь кошелёк и Fragment — деньги могли уйти. "
                    f"Если не ушли: /fragreset {idx + 1}")
    text = text.replace(FRAGMENT_SEED, "***")
    with LOCK:
        o["fragment_state"] = state
        save("star_orders_data.json", star_orders)
    try:
        bot.send_message(DEV_ID, text)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("fbuy_"))
def cb_fragment_buy(call):
    if call.from_user.id != DEV_ID:
        bot.answer_callback_query(call.id)
        return
    try:
        idx = int(call.data.split("_")[1])
        o = star_orders["list"][idx] if idx >= 0 else None
    except (ValueError, IndexError):
        o = None
    if o is None:
        bot.answer_callback_query(call.id)
        return
    if not FRAGMENT_ENABLED:
        bot.answer_callback_query(call.id, "Автопокупка не настроена", show_alert=True)
        return
    if o["status"] != "paid":
        bot.answer_callback_query(call.id, "Сначала подтверди оплату (/starok)", show_alert=True)
        return
    if o.get("fragment_state"):
        bot.answer_callback_query(call.id, f"Уже было: {o['fragment_state']}. Повтор — только через /fragreset", show_alert=True)
        return
    if not 50 <= int(o["stars"]) <= FRAGMENT_MAX_STARS:
        bot.answer_callback_query(call.id, f"Лимит автопокупки: от 50 до {FRAGMENT_MAX_STARS} ⭐", show_alert=True)
        return
    with LOCK:
        o["fragment_state"] = "buying"   # ставим ДО покупки, чтобы не купить дважды
        save("star_orders_data.json", star_orders)
    bot.answer_callback_query(call.id, "Покупаю…")
    threading.Thread(target=_fragment_buy, args=(idx,), daemon=True).start()


@bot.message_handler(commands=["fragreset"])
def fragreset_cmd(message):
    if not dev_only(message):
        return
    n, o = _star_arg(message)
    if o is None:
        bot.reply_to(message, "Напиши номер заявки: /fragreset 1")
        return
    if o.get("fragment_state") != "error":
        bot.reply_to(message, "Сбросить можно только заявку со статусом «ошибка».")
        return
    with LOCK:
        o.pop("fragment_state", None)
        save("star_orders_data.json", star_orders)
    bot.reply_to(message, f"Заявка №{n + 1}: можно покупать снова (кнопка в уведомлении или /starok {n + 1}).")


@bot.message_handler(commands=["stars"])
def stars_list_cmd(message):
    if not dev_only(message):
        return
    if not star_orders["list"]:
        bot.reply_to(message, "Заявок на звёзды пока нет.")
        return
    text = "⭐ Заявки на звёзды:\n\n"
    for i in range(max(0, len(star_orders["list"]) - 10), len(star_orders["list"])):
        o = star_orders["list"][i]
        text += f"№{i + 1} {o['date']} — {o['name']}: ⭐ {o['stars']} → {o['target']}, {o['rub']} ₽ [{STAR_STATUS[o['status']]}]\n"
    send_long(message.chat.id, text)


@bot.message_handler(commands=["starok", "stardone", "starno"])
def star_status_cmd(message):
    if not dev_only(message):
        return
    n, o = _star_arg(message)
    if o is None:
        bot.reply_to(message, "Напиши номер заявки, например: /starok 1")
        return
    cmd = message.text.split()[0].lstrip("/").split("@")[0]
    new = {"starok": "paid", "stardone": "done", "starno": "no"}[cmd]
    with LOCK:
        o["status"] = new
        save("star_orders_data.json", star_orders)
    bot.reply_to(message, f"Заявка №{n + 1}: {STAR_STATUS[new]}")
    if new == "paid":
        bot.send_message(DEV_ID, f"Купить ⭐ {o['stars']} для {o['target']}:", reply_markup=star_supplier_kb(n))
    msgs = {
        "paid": f"💰 Оплату получил! Отправляю ⭐ {o['stars']} на {o['target']} — напишу, когда будет готово.",
        "done": f"✅ Готово! ⭐ {o['stars']} отправлены на {o['target']}. Спасибо за покупку!",
        "no": f"Перевод пока не нашёл 🤔 Проверь сумму ({o['rub']} ₽) и номер ({SBP_PHONE}, {SBP_BANK}) и нажми «Я оплатил» ещё раз или напиши мне.",
    }
    if new == "no":
        with LOCK:
            o["status"] = "wait"
            save("star_orders_data.json", star_orders)
    try:
        bot.send_message(o["user_id"], msgs[new], reply_markup=None)
    except Exception:
        bot.send_message(DEV_ID, "Клиент недоступен — уведомление не доставлено.")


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
    try:
        bot.send_message(DEV_ID, (
            f"📈 Отчёт за {today_str}:\n\n"
            f"👥 Новых пользователей: {new_users}\n"
            f"🌍 Всего: {total}\n"
            f"💼 Новых заказов: {new_orders}"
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
