import telebot
import json
import os
import time
from datetime import datetime, timedelta
from telebot.types import LabeledPrice, ReplyKeyboardMarkup

TOKEN = os.environ.get("BOT_TOKEN")

# Ссылка на твой сайт для заказов
SITE_LINK = "https://codepen.io/zflffgaw-the-builder/pen/01a2359c-1e90-71c2-9692-42555ecc09ed/debug/"

bot = telebot.TeleBot(TOKEN)

# ID разработчика — премиум навсегда, без оплаты
DEV_ID = 7717764991

# Настройки оплаты
ORDER_PREPAY_STARS = 200  # предоплата в звёздах
ORDER_PREPAY_RUB = 400    # предоплата в рублях
SBP_PHONE = "+7 999 002 2856"  # номер для СБП
SBP_BANK = "Сбербанк"

# ==================== ДАННЫЕ ====================

ORDERS_FILE = "orders_data.json"
if os.path.exists(ORDERS_FILE):
    with open(ORDERS_FILE, "r", encoding="utf-8") as f:
        orders = json.load(f)
else:
    orders = {"list": []}  # [{user_id, name, text, contact, date, dev_msg_id}]

def save_orders():
    with open(ORDERS_FILE, "w", encoding="utf-8") as f:
        json.dump(orders, f, ensure_ascii=False, indent=2)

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

# Ожидание заказа
awaiting_order = set()      # ждём описание заказа
awaiting_contact = {}       # chat_id -> описание (ждём контакт)
awaiting_prepay = {}        # chat_id -> индекс заказа

def is_premium(user_id):
    if user_id == DEV_ID:
        return True
    exp = premium["users"].get(str(user_id), "")
    if not exp:
        return False
    return datetime.strptime(exp, "%Y-%m-%d %H:%M") >= datetime.now()

SUB_PRICE_STARS = 100  # цена Premium в звёздах

# ==================== КНОПОЧНОЕ МЕНЮ ====================

MAIN_MENU = ["💼 Заказать сайт", "⭐ Premium", "📋 Как заказать"]

def main_menu_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("💼 Заказать сайт")
    kb.row("⭐ Premium")
    kb.row("📋 Как заказать")
    return kb

# ==================== ТЕКСТЫ ====================

PREMIUM_
