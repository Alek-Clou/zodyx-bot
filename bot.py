import telebot
import json
import os
import threading
import time
import random
from datetime import datetime, timedelta
from telebot.types import LabeledPrice, ReplyKeyboardMarkup, InlineKeyboardMarkup, InlineKeyboardButton

TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN. Добавь его в переменные окружения сервера.")

# Ссылка на твой сайт для заказов
SITE_LINK = "https://codepen.io/zflffgaw-the-builder/pen/01a2359c-1e90-71c2-9692-42555ecc09ed/debug/"

bot = telebot.TeleBot(TOKEN)
BOT_USERNAME = None

# ID разработчика — премиум навсегда, без оплаты
DEV_ID = 7717764991

# ==================== ДАННЫЕ ====================

FILE = "secretary_data.json"
DATA_LOCK = threading.RLock()
def _load_secretary_data():
    if not os.path.exists(FILE):
        return {"users": {}}
    with open(FILE, "r", encoding="utf-8") as f:
        loaded = json.load(f)
    if "users" not in loaded:
        return {"users": {str(DEV_ID): {
            "tasks": loaded.get("tasks", []),
            "notes": loaded.get("notes", []),
            "reminders": loaded.get("reminders", [])
        }}}
    loaded.setdefault("users", {})
    return loaded
data = _load_secretary_data()

def get_data(user_id):
    with DATA_LOCK:
        return data["users"].setdefault(str(user_id), {
            "tasks": [], "notes": [], "reminders": []
        })

def save(user_id=None):
    with DATA_LOCK:
        tmp = FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, FILE)

BUSY_FILE = "busy_data.json"
if os.path.exists(BUSY_FILE):
    with open(BUSY_FILE, "r", encoding="utf-8") as f:
        busy = json.load(f)
else:
    busy = {"users": {}}
if "users" not in busy:
    busy = {"users": {str(DEV_ID): busy}}
def get_busy(user_id):
    return busy["users"].setdefault(str(user_id), {
        "on": False, "reply": "Сейчас я занят, отвечу позже! 🕐", "templates": {}
    })
def save_busy(user_id=None):
    with open(BUSY_FILE, "w", encoding="utf-8") as f:
        json.dump(busy, f, ensure_ascii=False, indent=2)

MUTE_FILE = "mute_data.json"
if os.path.exists(MUTE_FILE):
    with open(MUTE_FILE, "r", encoding="utf-8") as f:
        mutes = json.load(f)
else:
    mutes = {} # {chat_id: [user_id, ...]}

def save_mutes():
    with open(MUTE_FILE, "w", encoding="utf-8") as f:
        json.dump(mutes, f, ensure_ascii=False, indent=2)

LOCAL_MUTE_FILE = "local_mute_data.json"
if os.path.exists(LOCAL_MUTE_FILE):
    with open(LOCAL_MUTE_FILE, "r", encoding="utf-8") as f:
        local_mute = json.load(f)
else:
    local_mute = {"users": {}}
if "users" not in local_mute:
    local_mute = {"users": {str(DEV_ID): local_mute}}
def get_local_mute(user_id):
    return local_mute["users"].setdefault(str(user_id), {"on": False})
def save_local_mute(user_id=None):
    with open(LOCAL_MUTE_FILE, "w", encoding="utf-8") as f:
        json.dump(local_mute, f, ensure_ascii=False, indent=2)

SCHED_FILE = "schedule_data.json"
if os.path.exists(SCHED_FILE):
    with open(SCHED_FILE, "r", encoding="utf-8") as f:
        schedules = json.load(f)
else:
    schedules = []

def save_schedules():
    with open(SCHED_FILE, "w", encoding="utf-8") as f:
        json.dump(schedules, f, ensure_ascii=False, indent=2)

SUB_FILE = "premium_data.json"
if os.path.exists(SUB_FILE):
    with open(SUB_FILE, "r", encoding="utf-8") as f:
        premium = json.load(f)
else:
    premium = {"users": {}} # {user_id: "дата окончания"}

def save_premium():
    with open(SUB_FILE, "w", encoding="utf-8") as f:
        json.dump(premium, f, ensure_ascii=False, indent=2)

# Учёт пользователей бота
USERS_FILE = "users_data.json"
if os.path.exists(USERS_FILE):
    with open(USERS_FILE, "r", encoding="utf-8") as f:
        users_data = json.load(f)
else:
    users_data = {"users": {}} # {user_id: {"name": ..., "first_seen": ...}}

def save_users():
    with open(USERS_FILE, "w", encoding="utf-8") as f:
        json.dump(users_data, f, ensure_ascii=False, indent=2)

def register_user(user):
    uid = str(user.id)
    if uid not in users_data["users"]:
        users_data["users"][uid] = {
            "name": user.first_name,
            "first_seen": datetime.now().strftime("%d.%m.%Y %H:%M")
        }
        save_users()

# Заказы
ORDERS_FILE = "orders_data.json"
if os.path.exists(ORDERS_FILE):
    with open(ORDERS_FILE, "r", encoding="utf-8") as f:
        orders = json.load(f)
else:
    orders = {"list": []} # [{user_id, name, text, contact, date, dev_msg_id}]

def save_orders():
    with open(ORDERS_FILE, "w", encoding="utf-8") as f:
        json.dump(orders, f, ensure_ascii=False, indent=2)

# Баны (только разработчик)
BANS_FILE = "bans_data.json"
if os.path.exists(BANS_FILE):
    with open(BANS_FILE, "r", encoding="utf-8") as f:
        bans = json.load(f)
else:
    bans = {"list": {}} # {user_id: {"name": ..., "date": ...}}

def save_bans():
    with open(BANS_FILE, "w", encoding="utf-8") as f:
        json.dump(bans, f, ensure_ascii=False, indent=2)

def is_banned(user_id):
    return str(user_id) in bans["list"]

def resolve_target_id(text):
    """Достаёт ID из аргумента команды: '123456789' или 'id123456789'."""
    try:
        return int(text.strip().lstrip("id").strip())
    except ValueError:
        return None

# Ожидание заказа: сначала описание, потом контакт
awaiting_order = set() # ждём описание заказа
awaiting_contact = {} # chat_id -> описание (ждём контакт)
awaiting_prepay = {} # chat_id -> индекс заказа (звёзды)
ORDER_PREPAY_STARS = 200 # предоплата за заказ в звёздах
ORDER_PREPAY_RUB = 400 # предоплата за заказ в рублях
SBP_PHONE = "+7 999 002 2856" # твой номер для СБП
SBP_BANK = "Сбербанк" # твой банк

def is_premium(user_id):
    if user_id == DEV_ID:
        return True
    exp = premium["users"].get(str(user_id), "")
    if not exp:
        return False
    return datetime.strptime(exp, "%Y-%m-%d %H:%M") >= datetime.now()

SUB_PRICE_STARS = 100 # цена подписки в звёздах

# Команды, доступные ВСЕМ
FREE_COMMANDS = {"start", "help", "buy", "sub", "site", "premium", "menu", "portfolio", "learn"}

# Замок: пускает команду только для Premium
def premium_only(func):
    def wrapper(message):
        register_user(message.from_user)
        if message.text and message.text.startswith("/"):
            cmd = message.text.split()[0].split("@")[0][1:]
            if cmd not in FREE_COMMANDS and not is_premium(message.from_user.id):
                bot.reply_to(message, f"🔒 Команда /{cmd} доступна только с Premium.\nКупить: /buy ({SUB_PRICE_STARS} ⭐ за 30 дней)")
                return
        return func(message)
    return wrapper

def is_group_admin(chat_id, user_id):
    try:
        member = bot.get_chat_member(chat_id, user_id)
        return member.status in ("administrator", "creator")
    except Exception:
        return False

def is_muted(chat_id, user_id):
    return str(chat_id) in mutes and user_id in mutes[str(chat_id)]

# Приоритетная блокировка: этот обработчик регистрируется раньше остальных.
@bot.message_handler(func=lambda m: bool(m.from_user) and is_banned(m.from_user.id))
def early_ban_guard(message):
    if message.chat.type in ("group", "supergroup"):
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass
    return

# ==================== КНОПОЧНОЕ МЕНЮ ====================

MAIN_MENU = ["📌 Мои задачи", "📝 Заметки", "🕐 Напоминания", "💼 Заказать сайт", "⚙️ Настройки"]
SETTINGS_MENU = ["🔴 Режим занят", "💬 Шаблоны", "🔇 Мут", "⭐ Premium", "⬅️ Меню"]

def main_menu_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("📌 Мои задачи", "📝 Заметки")
    kb.row("🕐 Напоминания", "💼 Заказать сайт")
    kb.row("⚙️ Настройки")
    return kb

def settings_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🔴 Режим занят", "💬 Шаблоны")
    kb.row("🔇 Мут", "⭐ Premium")
    kb.row("⬅️ Меню")
    return kb

# ==================== ТЕКСТЫ ====================

PREMIUM_TEXT = (
    "⭐ Zodyx Premium — {price} за 30 дней\n\n"
    "🆓 БЕСПЛАТНО у всех:\n"
    "• Справка и меню (/help, кнопки)\n"
    "• Ссылка на сайт с работами (/site)\n"
    "• Мини-портфолио (/portfolio)\n"
    "• Мини-урок по сайтам (/learn)\n"
    "• Заказ сайта (кнопка «Заказать сайт»)\n"
    "• Общение со мной в личке\n\n"
    "💎 С PREMIUM открывается:\n"
    "• 📌 Дела: /add, /todo, /done, /clear\n"
    "• 📝 Заметки: /note, /notes\n"
    "• 🕐 Напоминания: /remind, /reminds\n"
    "• 📊 Статистика за неделю (/stats)\n"
    "• ⏰ Сообщения по расписанию (/sched)\n"
    "• 🔴 Автоответ «занят» (/busy, /free)\n"
    "• 💬 Шаблоны ответов (/newtpl, /tpl)\n"
    "• 🔇 Мут в группах и тишина (/mute)\n\n"
    "Короче: без Premium — базовые возможности,\n"
    "с Premium — полноценный секретарь 🙂\n\n"
    "Купить: /buy — проверить: /sub"
)

HELP_TEXT = (
    "Я Zodyx — твой AI-секретарь 🗂\n\n"
    "⭐ Premium открывает все команды!\n"
    "Подробнее и купить: /premium или /buy\n\n"
    "Или нажимай кнопки под полем ввода:\n"
    "📌 Мои задачи • 📝 Заметки • 🕐 Напоминания\n"
    "💼 Заказать сайт • ⚙️ Настройки\n\n"
    "💼 Заказы: /site, /portfolio — сайт и примеры работ\n"
    "🚀 Урок: /learn — как сделать свой первый сайт\n\n"
    "📌 Дела: /add, /todo, /done, /clear\n"
    "📝 Заметки: /note, /notes\n"
    "🕐 Напоминания: /remind, /reminds, /voice, /stats\n"
    "⏰ Расписание: /sched, /schedules, /unsched\n"
    "🔴 Режим «занят»: /busy, /free, /setreply\n"
    "💬 Шаблоны: /newtpl, /tpl\n"
    "🔇 Мут: /mute, /unmute"
)

PORTFOLIO_TEXT = (
    "💼 Моё мини-портфолио (примеры работ):\n\n"
    "1. Сайт-витрина с проектами\n👉 " + SITE_LINK + "\n\n"
    "Что я делаю:\n"
    "• Сайты-визитки и лендинги\n"
    "• Портфолио для школьников и новичков\n"
    "• Презентации\n\n"
    "Хочешь такой же сайт? Нажми «💼 Заказать сайт»\nили посмотри подробности: /site"
)

LEARN_TEXT = (
    "🚀 Как сделать простой сайт за 15 минут:\n\n"
    "1️⃣ Открой CodePen (бесплатно, регистрация не нужна)\n"
    "2️⃣ В поле HTML напиши:\n"
    "<h1>Мой первый сайт</h1>\n"
    "<p>Привет, мир!</p>\n\n"
    "3️⃣ В поле CSS добавь:\n"
    "body { background: #282c34; color: white; text-align: center; padding-top: 100px; font-family: Arial; }\n\n"
    "4️⃣ Готово — справа уже живой сайт! 🎉\n\n"
    "Мой шаблон для примера (можно копировать):\n👉 " + SITE_LINK + "\n\n"
    "Не хочется возиться самому? Нажми «💼 Заказать сайт» — сделаю за тебя 😉"
)

ORDER_TEMPLATES = [
    ("спасибо", "Спасибо за заявку! Получил, изучу и отвечу в ближайшее время 🙂"),
    ("срок", "Срок зависит от сложности. Обычно простой сайт — 1–2 дня. Скажите тему — назову точнее."),
    ("цена", "Цена зависит от объёма: простая визитка — дешевле, лендинг с разделами — дороже. Напишите тему, и я назову цену."),
    ("примеры", "Примеры моих работ можно посмотреть здесь:\n" + SITE_LINK),
    ("правки", "Правки — бесплатно! Скажите, что изменить, и я поправлю."),
]

# ==================== КОМАНДЫ ====================

@bot.message_handler(commands=["start"])
def start(message):
    register_user(message.from_user)
    bot.reply_to(message, "Привет! Я Zodyx — твой AI-секретарь 🗂\n\nНиже кнопки меню — жми и управляй без команд.\nПолная справка: /help", reply_markup=main_menu_kb())

@bot.message_handler(commands=["help"])
def help_cmd(message):
    bot.reply_to(message, HELP_TEXT)

@bot.message_handler(commands=["menu"])
def menu_cmd(message):
    bot.send_message(message.chat.id, "Главное меню 👇", reply_markup=main_menu_kb())

# ==================== ПОРТФОЛИО И УРОК (бесплатно) ====================

@bot.message_handler(commands=["portfolio"])
def portfolio_cmd(message):
    bot.reply_to(message, PORTFOLIO_TEXT)

@bot.message_handler(commands=["learn"])
def learn_cmd(message):
    bot.reply_to(message, LEARN_TEXT)

# ==================== ССЫЛКА НА САЙТ (бесплатно) ====================

@bot.message_handler(commands=["site"])
@premium_only
def send_site(message):
    bot.reply_to(message, f"💼 Мой сайт для заказов:\n{SITE_LINK}\n\nТам можно посмотреть примеры работ и оставить заявку — делаю сайты и презентации 🙂")

# ==================== ПОДРОБНО О PREMIUM (бесплатно) ====================

@bot.message_handler(commands=["premium"])
def premium_info(message):
    bot.reply_to(message, PREMIUM_TEXT.replace("{price}", f"{SUB_PRICE_STARS} ⭐"))

# ==================== СТАТИСТИКА (видна только разработчику) ====================

@bot.message_handler(commands=["users"])
def bot_users(message):
    if message.from_user.id != DEV_ID:
        return

    total = len(users_data["users"])
    payed = sum(
        1 for uid in users_data["users"]
        if int(uid) != DEV_ID and is_premium(int(uid))
    )
    orders_count = len(orders["list"])

    text = (
        "📊 Статистика бота (только для разработчика):\n\n"
        f"👥 Всего пользователей: {total}\n"
        f"⭐ Людей с Premium (без тебя): {payed}\n"
        f"💼 Всего заказов: {orders_count}\n\n"
        "Последние 10 пользователей:\n"
    )

    recent_items = list(users_data["users"].items())[-10:]
    if recent_items:
        for uid, info in recent_items:
            text += f"• {info['name']} (id {uid}) — с {info['first_seen']}\n"
    else:
        text += "Пока нет пользователей."

    bot.reply_to(message, text)

@bot.message_handler(commands=["orders"])
def bot_orders(message):
    if message.from_user.id != DEV_ID:
        return
    if not orders["list"]:
        bot.reply_to(message, "Заказов пока нет. Как появятся — увидишь их здесь.")
        return
    text = f"💼 Заказы (всего: {len(orders['list'])}):\n\n"
    total = len(orders["list"])
    for i in range(max(0, total - 10), total):
        o = orders["list"][i]
        num = i + 1
        pay_mark = ""
        if o.get("paid"):
            pay_mark = f" 💰 ОПЛАЧЕН ({o.get('paid_method', '')})"
        text += f"№{num} {o['date']} — {o['name']}{pay_mark}:\n{o['text']}\n📞 Контакт: {o.get('contact', 'не указан')}\n"
        if o.get("paid"):
            text += f"💰 Предоплата: {o.get('paid_amount', '')} ({o.get('paid_date', '')})\n"
        if o.get("sbp_claim") and not o.get("paid"):
            text += f"❗ Клиент заявил оплату по СБП — проверь перевод и подтверди: /payok {num}\n"
        text += "\n"
    bot.reply_to(message, text)

# ==================== ЗАКАЗ САЙТА (бесплатно) ====================

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text == "💼 Заказать сайт")
def order_button(message):
    register_user(message.from_user)
    awaiting_order.add(message.chat.id)
    bot.reply_to(message, (
        "Отлично! Опиши заказ одним сообщением:\n\n"
        "1. Тема сайта (портфолио, лендинг, магазин...)\n"
        "2. Срок (когда нужен)\n"
        "3. Бюджет (если есть)\n\n"
        "Напиши одним сообщением 🙂\n"
        "Отменить: напиши «отмена»"
    ))

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.chat.id in awaiting_order and m.text and not m.text.startswith("/"))
def order_receive(message):
    awaiting_order.discard(message.chat.id)
    if message.text.lower().strip() == "отмена":
        bot.reply_to(message, "Ладно, отменил 🙂 Если передумаешь — снова жми «💼 Заказать сайт».")
        return
    awaiting_contact[message.chat.id] = message.text
    bot.reply_to(message, (
        "Принял! Теперь напиши, как с тобой связаться:\n"
        "• @юзернейм в Telegram\n"
        "• или номер телефона\n"
        "• или напиши «ответь боту» — разработчик напишет тебе через меня\n\n"
        "Отменить: «отмена»"
    ))

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.chat.id in awaiting_contact and m.text and not m.text.startswith("/"))
def order_contact(message):
    contact = message.text.strip()
    order_text = awaiting_contact.pop(message.chat.id)
    if contact.lower() == "отмена":
        bot.reply_to(message, "Заявку отменил 🙂 Если передумаешь — снова жми «💼 Заказать сайт».")
        return
    orders["list"].append({
        "user_id": message.from_user.id,
        "name": message.from_user.first_name,
        "text": order_text,
        "contact": contact,
        "date": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "dev_msg_id": 0
    })
    save_orders()
    bot.reply_to(message, "📨 Заявка отправлена разработчику! Он ответит, как увидит.\nПока можешь глянуть примеры работ: /portfolio")
    order_idx = len(orders["list"]) - 1
    # Предоплата: два способа — звёзды (авто) и СБП в рублях
    bot.send_message(message.chat.id, (
        f"💰 Хочешь внести предоплату прямо сейчас — {ORDER_PREPAY_RUB} ₽ или {ORDER_PREPAY_STARS} ⭐?\n"
        "Оплатишь — возьмусь за заказ в первую очередь.\n"
        "Не хочешь сейчас — просто не плати: заявка уже принята."
    ))
    try:
        bot.send_invoice(
            message.chat.id,
            title="Предоплата за заказ",
            description=f"Предоплата за заказ сайта — начало работы в приоритете",
            invoice_payload=f"order_prepay_{order_idx}",
            provider_token="", # для Stars токен провайдера не нужен
            currency="XTR", # XTR = Telegram Stars
            prices=[LabeledPrice(label="Предоплата за заказ", amount=ORDER_PREPAY_STARS)]
        )
    except Exception:
        pass
    bot.send_message(message.chat.id, (
        f"💳 Оплата в рублях — перевод по СБП:\n\n"
        f"Сумма: {ORDER_PREPAY_RUB} ₽\n"
        f"Банк: {SBP_BANK}\n"
        f"Номер: {SBP_PHONE}\n\n"
        "Переведи деньги в приложении банка и нажми кнопку ниже — я проверю и подтвержу."
    ))
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("💳 Я оплатил (СБП)", callback_data=f"sbp_paid_{order_idx}"))
    bot.send_message(message.chat.id, "После перевода нажми кнопку 👇", reply_markup=kb)
    try:
        sent = bot.send_message(DEV_ID, (
            f"🔔 НОВЫЙ ЗАКАЗ №{order_idx + 1}!\n\n"
            f"👤 От: {message.from_user.first_name} (id {message.from_user.id})\n"
            f"📞 Контакт: {contact}\n"
            f"🕐 Когда: {datetime.now().strftime('%d.%m.%Y %H:%M')}\n\n"
            f"{order_text}\n\n"
            f"💬 Ответить клиенту: ответь (reply) на это сообщение — я перешлю ему твоё сообщение."
        ))
        orders["list"][-1]["dev_msg_id"] = sent.message_id
        save_orders()
        dev_replies[sent.message_id] = message.from_user.id
    except Exception:
        pass

# ===== Мост: разработчик отвечает клиенту через reply на уведомление =====
# Мост для ответов клиентам

dev_replies = {o.get("dev_msg_id", 0): o.get("user_id") for o in orders["list"] if o.get("dev_msg_id")}

@bot.message_handler(func=lambda m: m.from_user.id == DEV_ID and m.chat.type == "private" and m.reply_to_message is not None and not (m.text or "").startswith("/"))
def dev_reply_to_client(message):
    client_id = dev_replies.get(message.reply_to_message.message_id)
    if not client_id:
        return
    try:
        bot.send_message(client_id, f"💬 Ответ разработчика:\n\n{message.text}")
        bot.reply_to(message, "✅ Отправлено клиенту!")
    except Exception:
        bot.reply_to(message, "Не получилось отправить — возможно, клиент заблокировал бота.")

# ==================== ДЕЛА ====================

def tasks_text(user_id):
    user_data = get_data(user_id)
    if not user_data["tasks"]:
        return "Список дел пуст! 🎉 Можешь отдыхать."
    text = "📌 Твои дела:\n"
    for i, task in enumerate(user_data["tasks"], 1):
        status = "✅" if task["done"] else "⬜️"
        text += f"{i}. {status} {task['text']}\n"
    return text

@bot.message_handler(commands=["todo"])
@premium_only
def show_todo(message):
    bot.reply_to(message, tasks_text(message.from_user.id))

@bot.message_handler(commands=["add"])
@premium_only
def add_task(message):
    task_text = message.text.replace("/add", "").strip()
    if not task_text:
        bot.reply_to(message, "Напиши так: /add купить хлеб")
        return
    get_data(message.from_user.id)["tasks"].append({
        "text": task_text,
        "done": False,
        "created": datetime.now().strftime("%Y-%m-%d"),
        "done_at": ""
    })
    save()
    bot.reply_to(message, f"Добавил: «{task_text}» 📌\nТеперь у тебя {len(data['tasks'])} дел(а).")

@bot.message_handler(commands=["done"])
@premium_only
def done_task(message):
    try:
        num = int(message.text.replace("/done", "").strip()) - 1
        get_data(message.from_user.id)["tasks"][num]["done"] = True
        get_data(message.from_user.id)["tasks"][num]["done_at"] = datetime.now().strftime("%Y-%m-%d")
        save()
        bot.reply_to(message, f"Готово! ✅ «{data['tasks'][num]['text']}» отмечено сделанным.")
    except (ValueError, IndexError):
        bot.reply_to(message, "Напиши номер дела. Например: /done 1\nПосмотреть список: /todo")

@bot.message_handler(commands=["clear"])
@premium_only
def clear_tasks(message):
    get_data(message.from_user.id)["tasks"] = []
    save()
    bot.reply_to(message, "Список дел очищен! 🧹")

# ==================== ЗАМЕТКИ ====================

def notes_text(user_id):
    user_data = get_data(user_id)
    if not user_data.get("notes"):
        return "Заметок пока нет."
    text = "📖 Твои заметки:\n\n"
    for i, note in enumerate(user_data["notes"], 1):
        text += f"{i}. {note['text']}\n ({note['date']})\n"
    return text

@bot.message_handler(commands=["note"])
@premium_only
def add_note(message):
    note_text = message.text.replace("/note", "").strip()
    if not note_text:
        bot.reply_to(message, "Напиши так: /note пароль от вайфая: 12345678")
        return
    get_data(message.from_user.id).setdefault("notes", []).append({
        "text": note_text,
        "date": datetime.now().strftime("%d.%m.%Y %H:%M")
    })
    save()
    bot.reply_to(message, "Заметка сохранена 📝")

@bot.message_handler(commands=["notes"])
@premium_only
def show_notes(message):
    bot.reply_to(message, notes_text(message.from_user.id))

# ==================== НАПОМИНАНИЯ ====================

def reminders_text(user_id):
    user_data = get_data(user_id)
    active = [r for r in user_data.get("reminders", []) if not r["sent"]]
    if not active:
        return "Активных напоминаний нет."
    text = "🕐 Активные напоминания:\n"
    for r in active:
        text += f"• {r['text']} — {r['time']}\n"
    return text

@bot.message_handler(commands=["remind"])
@premium_only
def add_reminder(message):
    parts = message.text.replace("/remind", "").strip().split(" ", 2)
    if len(parts) < 3:
        bot.reply_to(message, "Напиши так:\n/remind 2026-12-10 15:00 позвонить маме")
        return
    try:
        datetime.strptime(parts[0] + " " + parts[1], "%Y-%m-%d %H:%M")
    except ValueError:
        bot.reply_to(message, "Не понял дату. Формат: ГГГГ-ММ-ДД ЧЧ:ММ\nНапример: 2026-12-10 15:00")
        return
    get_data(message.from_user.id).setdefault("reminders", []).append({
        "time": parts[0] + " " + parts[1],
        "text": parts[2],
        "chat_id": message.chat.id,
        "sent": False
    })
    save()
    bot.reply_to(message, f"Запомнил! 🕐 Напомню «{parts[2]}» в {parts[1]} {parts[0]}")

@bot.message_handler(commands=["reminds"])
@premium_only
def show_reminders(message):
    bot.reply_to(message, reminders_text(message.from_user.id))

# ==================== ПРЕМИУМ-ПОДПИСКА (Telegram Stars) ====================

@bot.message_handler(commands=["buy"])
def buy_subscription(message):
    bot.send_invoice(
        message.chat.id,
        title="Zodyx Premium на 30 дней",
        description="Все команды: дела, заметки, напоминания, статистика, автоответы, мут",
        invoice_payload="sub_month",
        provider_token="", # для Stars токен провайдера не нужен
        currency="XTR", # XTR = Telegram Stars
        prices=[LabeledPrice(label="Zodyx Premium", amount=SUB_PRICE_STARS)]
    )

@bot.pre_checkout_query_handler(func=lambda q: True)
def pre_checkout(query):
    payload = query.invoice_payload or ""
    if payload == "sub_month":
        bot.answer_pre_checkout_query(query.id, ok=True)
    elif payload.startswith("order_prepay_"):
        try:
            idx = int(payload.rsplit("_", 1)[1])
            o = orders["list"][idx]
            valid = int(o.get("user_id", 0)) == query.from_user.id and not o.get("paid")
        except (ValueError, IndexError, TypeError):
            valid = False
        bot.answer_pre_checkout_query(query.id, ok=valid,
            error_message=None if valid else "Счёт не относится к вашему заказу или уже оплачен.")
    else:
        bot.answer_pre_checkout_query(query.id, ok=False, error_message="Неизвестный счёт.")

@bot.message_handler(content_types=["successful_payment"])
def successful_payment(message):
    payload = message.successful_payment.invoice_payload
    if payload.startswith("order_prepay_"):
        try:
            idx = int(payload.split("_", 2)[2])
            o = orders["list"][idx]
            if int(o.get("user_id", 0)) != message.from_user.id or o.get("paid"):
                bot.reply_to(message, "Не удалось подтвердить оплату этого заказа.")
                return
            o["paid"] = True
            o["paid_method"] = "звёзды"
            o["paid_amount"] = f"{message.successful_payment.total_amount} ⭐"
            o["paid_date"] = datetime.now().strftime("%d.%m.%Y %H:%M")
            save_orders()
        except Exception:
            o = None
        bot.reply_to(message, "💰 Предоплата получена! Заказ помечен как оплаченный — берусь за него в первую очередь.")
        try:
            bot.send_message(DEV_ID, (
                "💰 ПРЕДОПЛАТА ПО ЗАКАЗУ (звёзды)!\n\n"
                f"👤 От: {message.from_user.first_name} (id {message.from_user.id})\n"
                f"💵 Сумма: {message.successful_payment.total_amount} ⭐\n"
                f"🕐 Когда: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
            ))
        except Exception:
            pass
        return
    exp = datetime.now() + timedelta(days=30)
    exp_str = exp.strftime("%Y-%m-%d %H:%M")
    premium["users"][str(message.from_user.id)] = exp_str
    save_premium()
    bot.reply_to(message, (
        "🎉 Оплата прошла! Zodyx Premium включён.\n"
        f"Действует до: {exp_str[:10]}\n\n"
        "Теперь тебе доступны ВСЕ команды — жми кнопки меню или /help!"
    ))

# ===== СБП: клиент нажал «Я оплатил» =====

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("sbp_paid_"))
def sbp_paid_cb(call):
    try:
        idx = int(call.data.split("_")[2])
        o = orders["list"][idx]
        if int(o.get("user_id", 0)) != call.from_user.id:
            bot.answer_callback_query(call.id, "Это не ваш заказ.", show_alert=True)
            return
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id)
        return
    o["sbp_claim"] = True
    save_orders()
    bot.answer_callback_query(call.id, "Отметил! Ждём проверки 🙂")
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id)
    except Exception:
        pass
    bot.send_message(call.message.chat.id, "❗ Заявку на оплату принял! Разработчик проверит перевод и подтвердит предоплату — я напишу.")
    try:
        bot.send_message(DEV_ID, (
            "❗ КЛИЕНТ ЗАЯВИЛ ОПЛАТУ ПО СБП!\n\n"
            f"👤 {o['name']} (id {o['user_id']})\n"
            f"💼 Заказ №{idx + 1}: {o['text'][:200]}\n"
            f"💵 Сумма к проверке: {ORDER_PREPAY_RUB} ₽\n\n"
            f"Проверь перевод на {SBP_PHONE} ({SBP_BANK}).\n"
            f"Подтвердить: /payok {idx + 1}\n"
            f"Отклонить: /payno {idx + 1}"
        ))
    except Exception:
        pass

@bot.message_handler(commands=["payok"])
def payok_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    arg = message.text.replace("/payok", "").strip()
    try:
        num = int(arg) - 1
        o = orders["list"][num]
    except (ValueError, IndexError):
        bot.reply_to(message, "Напиши номер заказа: /payok 1 (номера — в /orders)")
        return
    o["paid"] = True
    o["paid_method"] = "СБП"
    o["paid_amount"] = f"{ORDER_PREPAY_RUB} ₽"
    o["paid_date"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    save_orders()
    bot.reply_to(message, f"✅ Заказ №{num + 1} помечен как оплаченный (СБП).")
    try:
        bot.send_message(o["user_id"], (
            "💰 Предоплата подтверждена! Спасибо 🙏\n"
            "Заказ принят в работу в первую очередь — разработчик напишет, как возьмётся."
        ))
    except Exception:
        pass

@bot.message_handler(commands=["payno"])
def payno_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    arg = message.text.replace("/payno", "").strip()
    try:
        num = int(arg) - 1
        o = orders["list"][num]
    except (ValueError, IndexError):
        bot.reply_to(message, "Напиши номер заказа: /payno 1 (номера — в /orders)")
        return
    o["sbp_claim"] = False
    save_orders()
    bot.reply_to(message, f"Отметку снял. Заказ №{num + 1} остаётся неоплаченным.")
    try:
        bot.send_message(o["user_id"], (
            f"Хм, предоплату по заказу пока не нашёл 🤔\n\n"
            f"Если ты переводил — проверь сумму ({ORDER_PREPAY_RUB} ₽) и номер ({SBP_PHONE}, {SBP_BANK}), "
            "потом снова нажми «Я оплатил». Если передумал платить — всё нормально, заявка работает без предоплаты."
        ))
    except Exception:
        pass

# ===== /pay — клиент снова смотрит способы оплаты по своему заказу =====

@bot.message_handler(commands=["pay"])
def pay_info_cmd(message):
    mine = [i for i, o in enumerate(orders["list"]) if o["user_id"] == message.from_user.id and not o.get("paid")]
    if not mine:
        bot.reply_to(message, "У тебя нет неоплаченных заказов 🙂")
        return
    idx = mine[-1]
    bot.reply_to(message, (
        f"💳 Способы оплаты заказа:\n\n"
        f"1️⃣ Звёзды: /buy — счёт на {ORDER_PREPAY_STARS} ⭐ (оплатится автоматически)\n\n"
        f"2️⃣ СБП в рублях:\n"
        f"Сумма: {ORDER_PREPAY_RUB} ₽\n"
        f"Банк: {SBP_BANK}\n"
        f"Номер: {SBP_PHONE}\n"
        "Переведи и напиши /paid — отправлю заявку на проверку."
    ))
    try:
        bot.send_invoice(message.chat.id, title="Предоплата за заказ",
            description="Предоплата за заказ сайта",
            invoice_payload=f"order_prepay_{idx}", provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="Предоплата за заказ", amount=ORDER_PREPAY_STARS)])
    except Exception:
        bot.send_message(message.chat.id, "Не удалось выставить счёт в ⭐. Используй СБП или напиши разработчику.")

@bot.message_handler(commands=["paid"])
def paid_sbp_cmd(message):
    mine = [i for i, o in enumerate(orders["list"]) if o["user_id"] == message.from_user.id and not o.get("paid")]
    if not mine:
        bot.reply_to(message, "У тебя нет неоплаченных заказов 🙂")
        return
    idx = mine[-1]
    o = orders["list"][idx]
    o["sbp_claim"] = True
    save_orders()
    bot.reply_to(message, "❗ Заявку на оплату принял! Разработчик проверит перевод и подтвердит — я напишу.")
    try:
        bot.send_message(DEV_ID, (
            "❗ КЛИЕНТ ЗАЯВИЛ ОПЛАТУ ПО СБП!\n\n"
            f"👤 {o['name']} (id {o['user_id']})\n"
            f"💼 Заказ №{idx + 1}: {o['text'][:200]}\n"
            f"💵 Сумма к проверке: {ORDER_PREPAY_RUB} ₽\n\n"
            f"Проверь перевод на {SBP_PHONE} ({SBP_BANK}).\n"
            f"Подтвердить: /payok {idx + 1}\n"
            f"Отклонить: /payno {idx + 1}"
        ))
    except Exception:
        pass

@bot.message_handler(commands=["sub"])
def sub_status(message):
    if is_premium(message.from_user.id):
        if message.from_user.id == DEV_ID:
            bot.reply_to(message, "⭐ У тебя Zodyx Premium! Статус: разработчик — действует навсегда.\nВсе команды открыты: /help")
        else:
            exp = premium["users"][str(message.from_user.id)]
            bot.reply_to(message, f"⭐ У тебя Zodyx Premium! Действует до {exp[:10]}.\nВсе команды открыты: /help")
    else:
        bot.reply_to(message, f"У тебя пока нет Premium.\nЧто даёт Premium: /premium\nКупить: /buy ({SUB_PRICE_STARS} ⭐ за 30 дней)")

# ===== Премиум-команда: напоминание с пометкой «важно» =====

@bot.message_handler(commands=["voice"])
@premium_only
def premium_voice(message):
    bot.reply_to(message, "🎤 Опиши напоминание — я его запишу с пометкой «важно» (обычные напоминания и так работают через /remind).\nФормат: /voice 2026-12-10 15:00 созвон по заказу")

# ===== Премиум-команда: статистика за неделю =====

@bot.message_handler(commands=["stats"])
@premium_only
def premium_stats(message):
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")

    created_week = sum(1 for t in get_data(message.from_user.id)["tasks"] if t.get("created", "") > week_ago)
    done_week = sum(1 for t in get_data(message.from_user.id)["tasks"] if t.get("done_at", "") > week_ago)
    open_now = sum(1 for t in get_data(message.from_user.id)["tasks"] if not t["done"])
    old_done = sum(1 for t in get_data(message.from_user.id)["tasks"] if t["done"])

    notes_week = sum(1 for n in get_data(message.from_user.id).get("notes", []) if n.get("date", "")[:10] > week_ago)
    active_reminders = sum(1 for r in get_data(message.from_user.id).get("reminders", []) if not r["sent"])

    if created_week > 0:
        percent = round(done_week / created_week * 100)
    else:
        percent = 100 if done_week > 0 else 0

    if percent >= 80:
        verdict = "🔥 Отличный темп!"
    elif percent >= 50:
        verdict = "💪 Хорошо, но есть куда расти!"
    else:
        verdict = "🐢 Давай подтянем дела!"

    text = (
        f"📊 Статистика за неделю:\n\n"
        f"➕ Добавлено дел: {created_week}\n"
        f"✅ Выполнено: {done_week}\n"
        f"⬜️ Открытых сейчас: {open_now}\n"
        f"🏆 Всего закрыто за всё время: {old_done}\n\n"
        f"📝 Новых заметок: {notes_week}\n"
        f"🕐 Активных напоминаний: {active_reminders}\n\n"
        f"Продуктивность: {percent}%\n{verdict}"
    )
    bot.reply_to(message, text)

# ==================== РЕЖИМ «ЗАНЯТ» ====================

@bot.message_handler(commands=["busy"])
@premium_only
def busy_on(message):
    if message.from_user.id != message.chat.id:
        return
    get_busy(message.from_user.id)["on"] = True
    save_busy()
    bot.reply_to(message, "Режим «занят» ВКЛЮЧЁН 🔴\nТеперь я отвечаю за тебя всем, кто напишет боту.\nВыключить: /free")

@bot.message_handler(commands=["free"])
@premium_only
def busy_off(message):
    if message.from_user.id != message.chat.id:
        return
    get_busy(message.from_user.id)["on"] = False
    save_busy()
    bot.reply_to(message, "Режим «занят» ВЫКЛЮЧЕН 🟢\nТеперь ты отвечаешь сам 🙂")

@bot.message_handler(commands=["setreply"])
@premium_only
def set_reply(message):
    if message.from_user.id != message.chat.id:
        return
    text = message.text.replace("/setreply", "").strip()
    if not text:
        bot.reply_to(message, "Напиши так: /setreply Я на уроке, отвечу после 18:00")
        return
    get_busy(message.from_user.id)["reply"] = text
    save_busy()
    bot.reply_to(message, f"Теперь вместо тебя я говорю:\n«{text}»")

# ==================== ШАБЛОНЫ ====================

@bot.message_handler(commands=["newtpl"])
@premium_only
def new_template(message):
    if message.from_user.id != message.chat.id:
        return
    parts = message.text.replace("/newtpl", "").strip().split(" ", 1)
    if len(parts) < 2:
        bot.reply_to(message, "Напиши так: /newtpl дома Я дома, напишу позже")
        return
    get_busy(message.from_user.id)["templates"][parts[0]] = parts[1]
    save_busy()
    bot.reply_to(message, f"Шаблон «{parts[0]}» сохранён! Теперь пиши /tpl {parts[0]}")

@bot.message_handler(commands=["tpl"])
@premium_only
def use_template(message):
    if message.from_user.id != message.chat.id:
        return
    parts = message.text.split(" ", 1)
    key = parts[1].strip() if len(parts) > 1 else ""
    if not key:
        if get_busy(message.from_user.id)["templates"]:
            text = "💬 Твои шаблоны:\n" + "\n".join(f"/tpl {k}" for k in get_busy(message.from_user.id)["templates"])
        else:
            text = "Шаблонов пока нет.\nДобавить: /newtpl дома Я дома, напишу позже"
        bot.reply_to(message, text)
        return
    if key in get_busy(message.from_user.id)["templates"]:
        bot.reply_to(message, get_busy(message.from_user.id)["templates"][key])
    else:
        bot.reply_to(message, "Такого шаблона нет. Добавить: /newtpl " + key + " текст ответа")

# ===== Готовые шаблоны для ответов клиентам (только для разработчика) =====

@bot.message_handler(commands=["otpl"])
def order_templates_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    text = "💬 Готовые ответы для клиентов (копируй и вставляй):\n\n"
    for key, tpl in ORDER_TEMPLATES:
        text += f"🔹 {key}:\n«{tpl}»\n\n"
    text += "Чтобы шаблон был всегда под рукой — сохрани его себе: /note текст"
    bot.reply_to(message, text)

# ==================== МУТ (группа + личка) ====================

@bot.message_handler(commands=["mute"])
@premium_only
def mute_command(message):
    if message.chat.type in ("group", "supergroup"):
        if not is_group_admin(message.chat.id, message.from_user.id):
            bot.reply_to(message, "Мутить может только админ группы.")
            return
        if not message.reply_to_message:
            bot.reply_to(message, "Ответь командой /mute на сообщение человека, которого хочешь замутить.")
            return
        target = message.reply_to_message.from_user
        if target.is_bot:
            bot.reply_to(message, "Ботов мутить не нужно 🙂")
            return
        chat_mutes = mutes.setdefault(str(message.chat.id), [])
        if target.id in chat_mutes:
            bot.reply_to(message, f"{target.first_name} уже в муте.")
            return
        chat_mutes.append(target.id)
        save_mutes()
        try:
            bot.delete_message(message.chat.id, message.reply_to_message.message_id)
        except Exception:
            pass
        bot.reply_to(message, f"🔇 {target.first_name} замучен. Его сообщения будут удаляться.\nРазмутить: /unmute (ответом на любое его сообщение)")
        return
    if message.chat.type == "private":
        get_local_mute(message.from_user.id)["on"] = True
        save_local_mute()
        bot.reply_to(message, "🔇 Режим тишины ВКЛЮЧЁН. Обычные фразы игнорируются.\nВыключить: /unmute")

@bot.message_handler(commands=["unmute"])
@premium_only
def unmute_command(message):
    if message.chat.type == "private":
        if get_local_mute(message.from_user.id).get("on", False):
            get_local_mute(message.from_user.id)["on"] = False
            save_local_mute()
            bot.reply_to(message, "🔊 Режим тишины ВЫКЛЮЧЕН.")
        else:
            bot.reply_to(message, "Тишина и так выключена 🙂")
        return
    if message.chat.type in ("group", "supergroup"):
        if not is_group_admin(message.chat.id, message.from_user.id):
            bot.reply_to(message, "Размутить может только админ группы.")
            return
        if not message.reply_to_message:
            bot.reply_to(message, "Ответь /unmute на сообщение замученного человека.")
            return
        target = message.reply_to_message.from_user
        chat_mutes = mutes.get(str(message.chat.id), [])
        if target.id not in chat_mutes:
            bot.reply_to(message, f"{target.first_name} и не был в муте.")
            return
        chat_mutes.remove(target.id)
        save_mutes()
        bot.reply_to(message, f"🔊 {target.first_name} размучен.")

# ==================== БАН (только разработчик) ====================

@bot.message_handler(commands=["ban"])
def ban_command(message):
    if message.from_user.id != DEV_ID:
        return

    target_id = None
    target_name = ""

    # Вариант 1: ответом на сообщение (в группе или личке)
    if message.reply_to_message and message.reply_to_message.from_user:
        t = message.reply_to_message.from_user
        if t.is_bot:
            bot.reply_to(message, "Ботов банить не нужно 🙂")
            return
        if t.id == DEV_ID:
            bot.reply_to(message, "Себя банить нельзя 🙂")
            return
        target_id = t.id
        target_name = t.first_name
    else:
        # Вариант 2: по ID — /ban 123456789
        arg = message.text.replace("/ban", "", 1).strip()
        target_id = resolve_target_id(arg)
        if target_id is None:
            bot.reply_to(message, (
                "Как банить:\n"
                "• Ответь /ban на сообщение нарушителя (в группе или личке)\n"
                "• Или напиши: /ban 123456789 (ID возьми из /users)\n\n"
                "Забаненный перестаёт существовать для бота: сообщения игнорируются, в группах удаляются."
            ))
            return
        if target_id == DEV_ID:
            bot.reply_to(message, "Себя банить нельзя 🙂")
            return
        target_name = users_data["users"].get(str(target_id), {}).get("name", "неизвестно")

    uid = str(target_id)
    if uid in bans["list"]:
        bot.reply_to(message, f"{target_name} (id {uid}) уже забанен.")
        return
    bans["list"][uid] = {
        "name": target_name,
        "date": datetime.now().strftime("%d.%m.%Y %H:%M")
    }
    save_bans()
    # В группах заодно выгоняем нарушителя
    kicked = False
    if message.chat.type in ("group", "supergroup"):
        try:
            bot.kick_chat_member(message.chat.id, target_id)
            kicked = True
        except Exception:
            pass
    text = f"⛔ {target_name} (id {uid}) забанен НАВСЕГДА."
    if kicked:
        text += "\nВыгнал его из группы."
    text += "\nРазбанить: /unban " + uid
    bot.reply_to(message, text)

@bot.message_handler(commands=["unban"])
def unban_command(message):
    if message.from_user.id != DEV_ID:
        return

    target_id = None
    target_name = ""

    if message.reply_to_message and message.reply_to_message.from_user:
        t = message.reply_to_message.from_user
        target_id = t.id
        target_name = t.first_name
    else:
        arg = message.text.replace("/unban", "", 1).strip()
        target_id = resolve_target_id(arg)
        if target_id is None:
            bot.reply_to(message, "Как разбанить:\n• Ответь /unban на сообщение человека\n• Или напиши: /unban 123456789\n\nСписок забаненных: /bans")
            return
        target_name = users_data["users"].get(str(target_id), {}).get("name", bans["list"].get(str(target_id), {}).get("name", "неизвестно"))

    uid = str(target_id)
    if uid not in bans["list"]:
        bot.reply_to(message, f"{target_name} (id {uid}) и не был забанен.")
        return
    del bans["list"][uid]
    save_bans()
    # В группах можно снять и ограничение на вход
    if message.chat.type in ("group", "supergroup"):
        try:
            bot.unban_chat_member(message.chat.id, target_id)
        except Exception:
            pass
    bot.reply_to(message, f"🔊 {target_name} (id {uid}) разбанен. Снова может писать боту.")

@bot.message_handler(commands=["bans"])
def bans_list(message):
    if message.from_user.id != DEV_ID:
        return
    if not bans["list"]:
        bot.reply_to(message, "Забаненных нет. Всё чисто 🙂")
        return
    text = f"⛔ Забаненные (всего: {len(bans['list'])}):\n\n"
    for uid, info in bans["list"].items():
        text += f"• {info['name']} (id {uid}) — забанен {info['date']}\n Разбанить: /unban {uid}\n"
    bot.reply_to(message, text)

# ==================== АВТОМАТИЗАЦИЯ: РАСПИСАНИЕ ====================

@bot.message_handler(commands=["sched"])
@premium_only
def add_schedule(message):
    parts = message.text.replace("/sched", "").strip().split(" ", 1)
    if len(parts) < 2:
        bot.reply_to(message, "Напиши так:\n/sched 08:00 Доброе утро! Не забудь глянуть /todo")
        return
    try:
        datetime.strptime(parts[0], "%H:%M")
    except ValueError:
        bot.reply_to(message, "Не понял время. Формат: ЧЧ:ММ\nНапример: /sched 08:00 Доброе утро!")
        return
    schedules.append({
        "time": parts[0],
        "text": parts[1],
        "chat_id": message.chat.id,
        "daily": True,
        "last_sent": ""
    })
    save_schedules()
    bot.reply_to(message, f"⏰ Запланировал! Каждый день в {parts[0]} буду присылать:\n«{parts[1]}»")

@bot.message_handler(commands=["schedules"])
@premium_only
def show_schedules(message):
    mine = [s for s in schedules if s["chat_id"] == message.chat.id]
    if not mine:
        bot.reply_to(message, "Расписаний пока нет.\nДобавить: /sched 08:00 текст сообщения")
        return
    text = "⏰ Твои расписания:\n"
    for s in mine:
        text += f"• {s['time']} — {s['text']}\n"
    bot.reply_to(message, text)

@bot.message_handler(commands=["unsched"])
@premium_only
def remove_schedule(message):
    try:
        num = int(message.text.replace("/unsched", "").strip()) - 1
        mine = [s for s in schedules if s["chat_id"] == message.chat.id]
        removed = mine.pop(num)
        schedules.remove(removed)
        save_schedules()
        bot.reply_to(message, f"Убрал расписание на {removed['time']} 🗑")
    except (ValueError, IndexError):
        bot.reply_to(message, "Напиши номер. Посмотреть список: /schedules\nНапример: /unsched 1")

# ==================== КНОПКИ МЕНЮ ====================

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text in MAIN_MENU)
def main_menu_buttons(message):
    if message.text == "💼 Заказать сайт":
        order_button(message)
        return

    if message.text == "⚙️ Настройки":
        bot.send_message(message.chat.id, "Настройки — выбирай раздел 👇", reply_markup=settings_kb())
        return

    # Три кнопки с контентом — только для Premium
    if not is_premium(message.from_user.id):
        bot.reply_to(message, f"🔒 «{message.text}» доступно только с Premium.\nЧто даёт Premium: /premium\nКупить: /buy ({SUB_PRICE_STARS} ⭐ за 30 дней)")
        return

    if message.text == "📌 Мои задачи":
        bot.reply_to(message, tasks_text() + "\n\nДобавить дело: /add текст\nОтметить сделанным: /done номер")
    elif message.text == "📝 Заметки":
        bot.reply_to(message, notes_text() + "\n\nСохранить заметку: /note текст")
    elif message.text == "🕐 Напоминания":
        bot.reply_to(message, reminders_text() + "\n\nДобавить: /remind ГГГГ-ММ-ДД ЧЧ:ММ текст")

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text in SETTINGS_MENU)
def settings_buttons(message):
    if message.text == "⬅️ Меню":
        bot.send_message(message.chat.id, "Главное меню 👇", reply_markup=main_menu_kb())
        return

    if message.text == "⭐ Premium":
        bot.reply_to(message, PREMIUM_TEXT.replace("{price}", f"{SUB_PRICE_STARS} ⭐"))
        return

    # Остальные настройки — Premium
    if not is_premium(message.from_user.id):
        bot.reply_to(message, f"🔒 «{message.text}» доступно только с Premium.\nЧто даёт Premium: /premium\nКупить: /buy ({SUB_PRICE_STARS} ⭐ за 30 дней)")
        return

    if message.text == "🔴 Режим занят":
        status = "ВКЛЮЧЁН 🔴" if get_busy(message.from_user.id)["on"] else "ВЫКЛЮЧЕН 🟢"
        bot.reply_to(message, f"Режим «занят»: {status}\n\nВключить: /busy\nВыключить: /free\nСменить автоответ: /setreply текст")
    elif message.text == "💬 Шаблоны":
        bot.reply_to(message, "💬 Шаблоны — готовые ответы одним словом.\n\nСоздать: /newtpl ключ текст\nПоказать: /tpl ключ\nСписок: /tpl\n\nГотовые шаблоны для клиентов: /otpl")
    elif message.text == "🔇 Мут":
        bot.reply_to(message, "🔇 Мут — для групп и лички.\n\nВ группе: ответь /mute на сообщение нарушителя (нужны права админа у бота).\nВ личке: /mute включает тишину, /unmute выключает.")

# ==================== АВТО-РЕАКЦИИ В ГРУППАХ ====================

@bot.message_handler(func=lambda m: m.chat.type in ("group", "supergroup") and m.text and not m.text.startswith("/") and not is_muted(m.chat.id, m.from_user.id))
def group_auto_reaction(message):
    register_user(message.from_user)
    text = message.text.lower()
    global BOT_USERNAME
    if BOT_USERNAME is None:
        try:
            BOT_USERNAME = bot.get_me().username or ""
        except Exception:
            BOT_USERNAME = ""
    # 1. Упомянули бота через @
    if BOT_USERNAME and f"@{BOT_USERNAME}" in text:
        bot.reply_to(message, "Я тут! Напиши /help или /site — покажу, что умею.")
        return

    # 2. Про заказы и сайт
    order_keywords = ["нужно сделать", "нужен сайт", "нужна презентация", "сделать сайт",
                      "сделать презентацию", "заказ", "заказать", "кто может сделать"]
    if any(o in text for o in order_keywords):
        bot.reply_to(message, (
            f"💼 Слышал про заказ! Я делаю сайты и презентации.\n"
            f"Примеры работ: {SITE_LINK}\n\n"
            "Напиши мне в личку:\n"
            "• Тему\n"
            "• Дедлайн\n"
            "• Бюджет (если есть)"
        ))
        return

    # 3. Про код и CodePen
    code_keywords = ["код", "codepen", "html", "css", "как сделать сайт"]
    if any(k in text for k in code_keywords):
        bot.reply_to(message, "🧑‍💻 Могу подсказать по коду! А в /learn — короткий урок, как сделать свой первый сайт.")
        return

# ==================== ЛОВУШКИ (должны стоять ПОСЛЕДНИМИ!) ====================

# Забаненные: бот делает вид, что их не существует (личка — игнор)
@bot.message_handler(func=lambda m: m.chat.type == "private" and is_banned(m.from_user.id))
def ignore_banned_private(message):
    pass

# Забаненные: в группах удаляем их сообщения
@bot.message_handler(func=lambda m: m.chat.type in ("group", "supergroup") and is_banned(m.from_user.id))
def delete_banned_messages(message):
    try:
        bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass


# Автоответ «занят» — всем, кто пишет боту, пока включён режим
@bot.message_handler(func=lambda m: m.chat.type == "private" and get_busy(m.from_user.id)["on"])
def auto_reply(message):
    if message.text and message.text.startswith("/"):
        return
    bot.reply_to(message, get_busy(message.from_user.id)["reply"])

# Тишина в личке — молчим на обычные фразы
@bot.message_handler(func=lambda m: m.chat.type == "private" and get_local_mute(m.from_user.id).get("on", False))
def ignore_private_messages(message):
    pass

# Удаляем сообщения замученных в группах
@bot.message_handler(func=lambda m: m.chat.type in ("group", "supergroup") and str(m.chat.id) in mutes and m.from_user.id in mutes[str(m.chat.id)])
def delete_muted_messages(message):
    try:
        bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass

# ==================== ФОНОВЫЕ ЦИКЛЫ ====================

def check_reminders():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    changed = False
    with DATA_LOCK:
        for uid, user_data in data["users"].items():
            for r in user_data.get("reminders", []):
                if not r.get("sent", False) and now >= r["time"]:
                    try:
                        bot.send_message(r.get("chat_id", int(uid)), f"🔔 НАПОМИНАЮ: {r['text']}")
                    except Exception:
                        pass
                    r["sent"] = True
                    changed = True
    if changed:
        save()

def reminder_loop():
    while True:
        check_reminders()
        time.sleep(20)

def check_schedules():
    now_str = datetime.now().strftime("%H:%M")
    today = datetime.now().strftime("%Y-%m-%d")
    changed = False
    for s in schedules:
        if s["time"] == now_str and s["last_sent"] != today:
            try:
                bot.send_message(s["chat_id"], s["text"])
            except Exception:
                pass
            s["last_sent"] = today
            changed = True
    if changed:
        save_schedules()

def scheduler_loop():
    while True:
        check_schedules()
        time.sleep(20)

# Ежедневный отчёт разработчику — раз в день около 21:00
REPORT_FILE = "report_data.json"
if os.path.exists(REPORT_FILE):
    with open(REPORT_FILE, "r", encoding="utf-8") as f:
        report_data = json.load(f)
else:
    report_data = {"last_report": "", "prev_total": 0}

def save_report():
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        json.dump(report_data, f, ensure_ascii=False, indent=2)

def send_daily_report():
    today = datetime.now().strftime("%Y-%m-%d")
    if report_data.get("last_report") == today:
        return
    if datetime.now().hour < 21:
        return
    total = len(users_data["users"])
    new_users = total - report_data.get("prev_total", 0)
    today_str = datetime.now().strftime("%d.%m.%Y")
    new_orders = sum(1 for o in orders["list"] if o["date"].startswith(today_str))
    new_premium = sum(1 for uid, exp in premium["users"].items()
                      if uid in users_data["users"] and users_data["users"][uid]["first_seen"].startswith(today_str))
    try:
        bot.send_message(DEV_ID, (
            f"📈 Ежедневный отчёт за {today_str}:\n\n"
            f"👥 Новых пользователей: {new_users}\n"
            f"🌍 Всего пользователей: {total}\n"
            f"💼 Новых заказов: {new_orders}\n"
            f"⭐ Новых Premium: {new_premium}\n\n"
            f"Подробнее: /users и /orders"
        ))
    except Exception:
        pass
    report_data["last_report"] = today
    report_data["prev_total"] = total
    save_report()

def report_loop():
    while True:
        send_daily_report()
        time.sleep(600)

threading.Thread(target=reminder_loop, daemon=True).start()
threading.Thread(target=scheduler_loop, daemon=True).start()
threading.Thread(target=report_loop, daemon=True).start()

print("Zodyx на связи! 🗂 (Ctrl+C чтобы остановить)")
bot.infinity_polling()
