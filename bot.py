import telebot
import json
import os
import threading
import time
import random
from datetime import datetime, timedelta
from telebot.types import LabeledPrice, ReplyKeyboardMarkup

TOKEN = os.environ.get("BOT_TOKEN")

SITE_LINK = "https://codepen.io/zflffgaw-the-builder/pen/01a2359c-1e90-71c2-9692-42555ecc09ed/debug/"

bot = telebot.TeleBot(TOKEN)

DEV_ID = 7717764991

# ==================== ДАННЫЕ ====================

FILE = "secretary_data.json"
if os.path.exists(FILE):
    with open(FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
else:
    data = {"tasks": [], "notes": [], "reminders": []}

def save():
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

BUSY_FILE = "busy_data.json"
if os.path.exists(BUSY_FILE):
    with open(BUSY_FILE, "r", encoding="utf-8") as f:
        busy = json.load(f)
else:
    busy = {"on": False, "reply": "Сейчас я занят, отвечу позже! 🕐", "templates": {}}

def save_busy():
    with open(BUSY_FILE, "w", encoding="utf-8") as f:
        json.dump(busy, f, ensure_ascii=False, indent=2)

MUTE_FILE = "mute_data.json"
if os.path.exists(MUTE_FILE):
    with open(MUTE_FILE, "r", encoding="utf-8") as f:
        mutes = json.load(f)
else:
    mutes = {}  # {chat_id: [user_id, ...]}

def save_mutes():
    with open(MUTE_FILE, "w", encoding="utf-8") as f:
        json.dump(mutes, f, ensure_ascii=False, indent=2)

LOCAL_MUTE_FILE = "local_mute_data.json"
if os.path.exists(LOCAL_MUTE_FILE):
    with open(LOCAL_MUTE_FILE, "r", encoding="utf-8") as f:
        local_mute = json.load(f)
else:
    local_mute = {"on": False}

def save_local_mute():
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
    premium = {"users": {}}  # {user_id: "дата окончания"}

def save_premium():
    with open(SUB_FILE, "w", encoding="utf-8") as f:
        json.dump(premium, f, ensure_ascii=False, indent=2)

USERS_FILE = "users_data.json"
if os.path.exists(USERS_FILE):
    with open(USERS_FILE, "r", encoding="utf-8") as f:
        users_data = json.load(f)
else:
    users_data = {"users": {}}  # {user_id: {"name": ..., "first_seen": ...}}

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

ORDERS_FILE = "orders_data.json"
if os.path.exists(ORDERS_FILE):
    with open(ORDERS_FILE, "r", encoding="utf-8") as f:
        orders = json.load(f)
else:
    orders = {"list": []}  # [{user_id, name, text, contact, date, dev_msg_id}]

def save_orders():
    with open(ORDERS_FILE, "w", encoding="utf-8") as f:
        json.dump(orders, f, ensure_ascii=False, indent=2)

awaiting_order = set()
awaiting_contact = {}

def is_premium(user_id):
    if user_id == DEV_ID:
        return True
    exp = premium["users"].get(str(user_id), "")
    if not exp:
        return False
    try:
        exp_dt = datetime.strptime(exp, "%Y-%m-%d %H:%M")
        return exp_dt >= datetime.now()
    except ValueError:
        return False

SUB_PRICE_STARS = 100

FREE_COMMANDS = {"start", "help", "buy", "sub", "site", "premium", "menu", "portfolio", "learn"}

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
    "Короче: без Premium — просто поболтать,\n"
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
    "🔇 Мут: /mute, /unmute\n\n"
    "💬 А поболтать со мной можно и без Premium!"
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

@bot.message_handler(commands=["portfolio"])
def portfolio_cmd(message):
    bot.reply_to(message, PORTFOLIO_TEXT)

@bot.message_handler(commands=["learn"])
def learn_cmd(message):
    bot.reply_to(message, LEARN_TEXT)

@bot.message_handler(commands=["site"])
@premium_only
def send_site(message):
    bot.reply_to(message, f"💼 Мой сайт для заказов:\n{SITE_LINK}\n\nТам можно посмотреть примеры работ и оставить заявку — делаю сайты и презентации 🙂")

@bot.message_handler(commands=["premium"])
def premium_info(message):
    bot.reply_to(message, PREMIUM_TEXT.replace("{price}", f"{SUB_PRICE_STARS} ⭐"))

# Обновлённая статистика: показывает и числа, и имена пользователей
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
    for o in orders["list"][-10:]:
        text += f"• {o['date']} — {o['name']}:\n{o['text']}\n📞 Контакт: {o.get('contact', 'не указан')}\n\n"
    bot.reply_to(message, text)

# ==================== ЗАКАЗ САЙТА ====================

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text == "💼 Заказать сайт")
def order_button(message):
    register_user(message.from_user)
    awaiting_order.add(message.chat.id)
    bot.reply_to(message, (
        "Отлично! Опиши заказ одним сообщением:\n
