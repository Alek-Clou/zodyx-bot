import telebot
import json
import os
import time
import threading
import requests
from datetime import datetime, timedelta
from telebot.types import LabeledPrice, ReplyKeyboardMarkup, InlineKeyboardMarkup, InlineKeyboardButton

TOKEN = os.environ.get("BOT_TOKEN")
SITE_LINK = "https://codepen.io/zflffgaw-the-builder/pen/01a2359c-1e90-71c2-9692-42555ecc09ed/debug/"
bot = telebot.TeleBot(TOKEN)
DEV_ID = 7717764991

ORDER_PREPAY_STARS = 200   # предоплата в звёздах
ORDER_PREPAY_RUB = 400     # предоплата в рублях
SBP_PHONE = "+7 999 002 2856"
SBP_BANK = "Сбербанк"
SUB_PRICE_STARS = 100      # Premium за 30 дней

AI_API_KEY = os.environ.get("YANDEX_API_KEY", "")
AI_FOLDER_ID = os.environ.get("YANDEX_FOLDER_ID", "")

def load(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

orders = load("orders_data.json", {"list": []})
premium = load("premium_data.json", {"users": {}})
users_data = load("users_data.json", {"users": {}})
bans = load("bans_data.json", {"list": {}})
ai_settings = load("ai_data.json", {"users": {}})  # {uid: true/false} — по умолчанию включён

awaiting_order = set()
awaiting_contact = {}
dev_replies = {o.get("dev_msg_id", 0): o.get("user_id") for o in orders["list"] if o.get("dev_msg_id")}

def register_user(user):
    uid = str(user.id)
    if uid not in users_data["users"]:
        users_data["users"][uid] = {
            "name": user.first_name,
            "first_seen": datetime.now().strftime("%d.%m.%Y %H:%M")
        }
        save("users_data.json", users_data)

def is_banned(uid):
    return str(uid) in bans["list"]

def is_premium(uid):
    if uid == DEV_ID:
        return True
    exp = premium["users"].get(str(uid), "")
    return bool(exp) and datetime.strptime(exp, "%Y-%m-%d %H:%M") >= datetime.now()

def is_ai_on(uid):
    return ai_settings["users"].get(str(uid), True)

# ==================== КНОПОЧНОЕ МЕНЮ ====================

MAIN_MENU = ["💼 Заказать сайт", "⭐ Premium", "🌐 Портфолио", "📋 Как заказать", "🤖 ИИ вкл/выкл"]

def main_menu_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("💼 Заказать сайт")
    kb.row("⭐ Premium", "🌐 Портфолио")
    kb.row("📋 Как заказать")
    kb.row("🤖 ИИ вкл/выкл")
    return kb

# ==================== ТЕКСТЫ ====================

PREMIUM_TEXT = (
    "⭐ Zodyx Premium — 100 ⭐ за 30 дней\n\n"
    "Что даёт:\n"
    "• Твои заказы рассматриваются ПЕРВЫМИ\n"
    "• Пометка ⭐ возле твоих заявок\n"
    "• Приоритет при равных сроках\n\n"
    "Купить — кнопка ниже 👇"
)

PORTFOLIO_TEXT = (
    "💼 Моё мини-портфолио:\n\n"
    "1. Сайт-витрина с проектами\n👉 " + SITE_LINK + "\n\n"
    "Что я делаю:\n"
    "• Сайты-визитки и лендинги\n"
    "• Портфолио для новичков\n"
    "• Презентации\n\n"
    "Хочешь такой же? Жми «💼 Заказать сайт»"
)

HOW_TEXT = (
    "📋 Как заказать:\n\n"
    "1. Жми «💼 Заказать сайт»\n"
    "2. Опиши заказ: тема, срок, бюджет\n"
    "3. Напиши контакт для связи\n"
    "4. Заявка уходит мне — отвечаю в личке\n\n"
    "Предоплата (по желанию, после заявки):\n"
    "• СБП: " + str(ORDER_PREPAY_RUB) + " ₽ на " + SBP_PHONE + " (" + SBP_BANK + ")\n"
    "• Или счёт в звёздах придёт сразу после заявки\n"
    "Оплатил — работаю над заказом в первую очередь."
)

ORDER_TEMPLATES = [
    ("спасибо", "Спасибо за заявку! Получил, изучу и отвечу в ближайшее время 🙂"),
    ("срок", "Срок зависит от сложности. Обычно простой сайт — 1–2 дня. Скажите тему — назову точнее."),
    ("цена", "Цена зависит от объёма: простая визитка — дешевле, лендинг с разделами — дороже. Напишите тему, и я назову цену."),
    ("примеры", "Примеры моих работ можно посмотреть здесь:\n" + SITE_LINK),
    ("правки", "Правки — бесплатно! Скажите, что изменить, и я поправлю."),
]

# ==================== ИИ-ЧАТ (YandexGPT) ====================

AI_SYSTEM_PROMPT = (
    "Ты — Zodyx, дружелюбный помощник в Telegram-боте. Помогаешь принимать заказы "
    "на сайты и презентации. Отвечай кратко (2-5 предложений), по-русски, живо и "
    "по-дружески. Если спрашивают про заказ, цены или сроки — подскажи описать заказ "
    "через кнопку «Заказать сайт»; точные цены обсуждаются с разработчиком индивидуально. "
    "Примеры работ: " + SITE_LINK + " Не выдумывай факты о себе, не спорь на острые темы."
)

ai_last = {}

def ask_ai(user_id, text):
    if not AI_API_KEY or not AI_FOLDER_ID:
        print("ОШИБКА ИИ: не найдены переменные YANDEX_API_KEY или YANDEX_FOLDER_ID")
        return None
    now = time.time()
    if now - ai_last.get(user_id, 0) < 3:
        return "__cooldown__"
    ai_last[user_id] = now
    try:
        r = requests.post(
            "https://llm.api.cloud.yandex.net/foundationModels/v1/completion",
            headers={"Authorization": "Api-Key " + AI_API_KEY},
            json={
                "modelUri": "gpt://" + AI_FOLDER_ID + "/yandexgpt/latest",
                "completionOptions": {"temperature": 0.6, "maxTokens": 300},
                "messages": [
                    {"role": "system", "content": AI_SYSTEM_PROMPT},
                    {"role": "user", "content": text}
                ]
            },
            timeout=30
        )
        if r.status_code != 200:
            print("ОШИБКА ИИ: код", r.status_code, "| ответ Яндекса:", r.text[:500])
            return None
        return r.json()["result"]["alternatives"][0]["message"]["text"]
    except Exception as e:
        print("ОШИБКА ИИ:", repr(e))
        return None

# ==================== ПОКУПКА PREMIUM ====================

def send_invoice_sub(chat_id):
    bot.send_invoice(
        chat_id,
        title="Zodyx Premium на 30 дней",
        description="Приоритет в очереди заказов на 30 дней",
        invoice_payload="sub_month",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Zodyx Premium", amount=SUB_PRICE_STARS)]
    )

@bot.pre_checkout_query_handler(func=lambda q: True)
def pre_checkout(query):
    bot.answer_pre_checkout_query(query.id, ok=True)

@bot.message_handler(content_types=["successful_payment"])
def successful_payment(message):
    payload = message.successful_payment.invoice_payload
    if payload.startswith("order_prepay_"):
        try:
            idx = int(payload.split("_", 2)[2])
            o = orders["list"][idx]
            o["paid"] = True
            o["paid_method"] = "звёзды"
            o["paid_amount"] = f"{message.successful_payment.total_amount} ⭐"
            o["paid_date"] = datetime.now().strftime("%d.%m.%Y %H:%M")
            save("orders_data.json", orders)
        except Exception:
            o = None
        bot.reply_to(message, "💰 Предоплата получена! Заказ помечен как оплаченный.")
        try:
            bot.send_message(DEV_ID, f"💰 ПРЕДОПЛАТА (звёзды)!\n👤 {message.from_user.first_name} (id {message.from_user.id})\n💵 {message.successful_payment.total_amount} ⭐")
        except Exception:
            pass
        return
    exp = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M")
    premium["users"][str(message.from_user.id)] = exp
    save("premium_data.json", premium)
    bot.reply_to(message, f"🎉 Premium включён! Действует до {exp[:10]}.\nТвои заказы теперь в приоритете ⭐")

@bot.callback_query_handler(func=lambda c: c.data == "buy_sub")
def buy_sub_cb(call):
    bot.answer_callback_query(call.id)
    send_invoice_sub(call.message.chat.id)

# ==================== /start ====================

@bot.message_handler(commands=["start"])
def start(message):
    if is_banned(message.from_user.id):
        return
    register_user(message.from_user)
    bot.reply_to(message, "Привет! Я Zodyx — делаю сайты и презентации 💼\nЖми кнопки ниже, а можешь просто написать мне вопрос — отвечу 🤖", reply_markup=main_menu_kb())

# ==================== АДМИН-КОМАНДЫ (только для тебя) ====================

@bot.message_handler(commands=["users"])
def users_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    total = len(users_data["users"])
    payed = sum(1 for uid in users_data["users"] if int(uid) != DEV_ID and is_premium(int(uid)))
    text = f"📊 Пользователей: {total}\n⭐ С Premium (без тебя): {payed}\n💼 Заказов: {len(orders['list'])}\n\nПоследние 10:\n"
    for uid, info in list(users_data["users"].items())[-10:]:
        text += f"• {info['name']} (id {uid}) — с {info['first_seen']}\n"
    bot.reply_to(message, text)

@bot.message_handler(commands=["orders"])
def orders_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    if not orders["list"]:
        bot.reply_to(message, "Заказов пока нет.")
        return
    text = f"💼 Заказы (всего: {len(orders['list'])}):\n\n"
    for i in range(max(0, len(orders["list"]) - 10), len(orders["list"])):
        o = orders["list"][i]
        mark = f" 💰 ОПЛАЧЕН ({o.get('paid_method', '')})" if o.get("paid") else ""
        star = " ⭐" if o.get("user_id") != DEV_ID and is_premium(o.get("user_id", 0)) else ""
        text += f"№{i + 1} {o['date']} — {o['name']}{star}{mark}\n{o['text']}\n📞 {o.get('contact', 'не указан')}\n"
        if o.get("sbp_claim") and not o.get("paid"):
            text += f"❗ Заявил оплату СБП — проверь перевод: /payok {i + 1}\n"
        text += "\n"
    bot.reply_to(message, text)

@bot.message_handler(commands=["otpl"])
def otpl_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    text = "💬 Готовые ответы для клиентов (копируй и вставляй):\n\n"
    for key, tpl in ORDER_TEMPLATES:
        text += f"🔹 {key}:\n«{tpl}»\n\n"
    bot.reply_to(message, text)

# ==================== ЗАКАЗ САЙТА ====================

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text == "💼 Заказать сайт")
def order_button(message):
    register_user(message.from_user)
    awaiting_order.add(message.chat.id)
    bot.reply_to(message, (
        "Отлично! Опиши заказ одним сообщением:\n\n"
        "1. Тема сайта (портфолио, лендинг, магазин...)\n"
        "2. Срок (когда нужен)\n"
        "3. Бюджет (если есть)\n\n"
        "Отменить: напиши «отмена»"
    ))

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.chat.id in awaiting_order and m.text and not m.text.startswith("/") and m.text not in MAIN_MENU)
def order_receive(message):
    awaiting_order.discard(message.chat.id)
    if message.text.lower().strip() == "отмена":
        bot.reply_to(message, "Отменил 🙂 Если передумаешь — снова жми «💼 Заказать сайт».")
        return
    awaiting_contact[message.chat.id] = message.text
    bot.reply_to(message, (
        "Принял! Теперь напиши, как с тобой связаться:\n"
        "• @юзернейм в Telegram\n"
        "• или номер телефона\n\n"
        "Отменить: «отмена»"
    ))

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.chat.id in awaiting_contact and m.text and not m.text.startswith("/") and m.text not in MAIN_MENU)
def order_contact(message):
    contact = message.text.strip()
    order_text = awaiting_contact.pop(message.chat.id)
    if contact.lower() == "отмена":
        bot.reply_to(message, "Заявку отменил 🙂")
        return
    orders["list"].append({
        "user_id": message.from_user.id,
        "name": message.from_user.first_name,
        "text": order_text,
        "contact": contact,
        "date": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "dev_msg_id": 0
    })
    save("orders_data.json", orders)
    order_idx = len(orders["list"]) - 1
    bot.reply_to(message, "📨 Заявка отправлена! Отвечу, как увижу.\nПримеры работ: кнопка «🌐 Портфолио»")

    # Способ 1: счёт в звёздах (авто)
    bot.send_message(message.chat.id, (
        f"💰 Предоплата — по желанию: {ORDER_PREPAY_RUB} ₽ или {ORDER_PREPAY_STARS} ⭐\n"
        "Оплатишь — возьмусь за заказ в первую очередь.\n"
        "Не хочешь — заявка всё равно принята."
    ))
    try:
        bot.send_invoice(
            message.chat.id,
            title="Предоплата за заказ",
            description="Предоплата за заказ сайта",
            invoice_payload=f"order_prepay_{order_idx}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="Предоплата за заказ", amount=ORDER_PREPAY_STARS)]
        )
    except Exception:
        pass

    # Способ 2: СБП в рублях
    bot.send_message(message.chat.id, (
        f"💳 Или переведи в рублях по СБП:\n\n"
        f"Сумма: {ORDER_PREPAY_RUB} ₽\n"
        f"Банк: {SBP_BANK}\n"
        f"Номер: {SBP_PHONE}\n\n"
        "Переведи в приложении банка и нажми кнопку ниже 👇"
    ))
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("💳 Я оплатил (СБП)", callback_data=f"sbp_paid_{order_idx}"))
    bot.send_message(message.chat.id, "После перевода нажми кнопку:", reply_markup=kb)

    try:
        star = " ⭐ PREMIUM" if message.from_user.id != DEV_ID and is_premium(message.from_user.id) else ""
        sent = bot.send_message(DEV_ID, (
            f"🔔 НОВЫЙ ЗАКАЗ №{order_idx + 1}{star}!\n\n"
            f"👤 {message.from_user.first_name} (id {message.from_user.id})\n"
            f"📞 Контакт: {contact}\n"
            f"🕐 {datetime.now().strftime('%d.%m.%Y %H:%M')}\n\n"
            f"{order_text}\n\n"
            f"💬 Ответить: reply на это сообщение."
        ))
        orders["list"][-1]["dev_msg_id"] = sent.message_id
        save("orders_data.json", orders)
        dev_replies[sent.message_id] = message.from_user.id
    except Exception:
        pass

# ===== Ответ клиенту: reply на уведомление о заказе =====

@bot.message_handler(func=lambda m: m.from_user.id == DEV_ID and m.chat.type == "private" and m.reply_to_message is not None and not (m.text or "").startswith("/"))
def dev_reply_to_client(message):
    client_id = dev_replies.get(message.reply_to_message.message_id)
    if not client_id:
        return
    try:
        bot.send_message(client_id, f"💬 Ответ разработчика:\n\n{message.text}")
        bot.reply_to(message, "✅ Отправлено клиенту!")
    except Exception:
        bot.reply_to(message, "Не вышло — возможно, клиент заблокировал бота.")

# ===== СБП: клиент нажал «Я оплатил» =====

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("sbp_paid_"))
def sbp_paid_cb(call):
    try:
        idx = int(call.data.split("_")[2])
        o = orders["list"][idx]
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id)
        return
    if o.get("sbp_claim") or o.get("paid"):
        bot.answer_callback_query(call.id, "Заявка уже отправлена, ждём проверки 🙂")
        return
    o["sbp_claim"] = True
    save("orders_data.json", orders)
    bot.answer_callback_query(call.id, "Отметил! Ждём проверки 🙂")
    bot.send_message(call.message.chat.id, "❗ Принял! Проверю перевод и напишу подтверждение.")
    try:
        bot.send_message(DEV_ID, (
            f"❗ ЗАЯВИЛ ОПЛАТУ ПО СБП!\n\n"
            f"👤 {o['name']} (id {o['user_id']})\n"
            f"💼 Заказ №{idx + 1}\n"
            f"💵 Сумма: {ORDER_PREPAY_RUB} ₽\n\n"
            f"Подтвердить: /payok {idx + 1}\n"
            f"Отклонить: /payno {idx + 1}"
        ))
    except Exception:
        pass

@bot.message_handler(commands=["payok"])
def payok_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    try:
        num = int(message.text.replace("/payok", "").strip()) - 1
        o = orders["list"][num]
    except (ValueError, IndexError):
        bot.reply_to(message, "Напиши номер заказа: /payok 1")
        return
    o["paid"] = True
    o["paid_method"] = "СБП"
    o["paid_amount"] = f"{ORDER_PREPAY_RUB} ₽"
    o["paid_date"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    save("orders_data.json", orders)
    bot.reply_to(message, f"✅ Заказ №{num + 1} помечен как оплаченный (СБП).")
    try:
        bot.send_message(o["user_id"], "💰 Предоплата подтверждена! Берусь за заказ в первую очередь — напишу, как возьмусь.")
    except Exception:
        pass

@bot.message_handler(commands=["payno"])
def payno_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    try:
        num = int(message.text.replace("/payno", "").strip()) - 1
        o = orders["list"][num]
    except (ValueError, IndexError):
        bot.reply_to(message, "Напиши номер заказа: /payno 1")
        return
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

# ==================== БАН ====================

@bot.message_handler(commands=["ban"])
def ban_cmd(message):
    if message.from_user.id != DEV_ID:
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
    bans["list"][uid] = {"name": tname, "date": datetime.now().strftime("%d.%m.%Y %H:%M")}
    save("bans_data.json", bans)
    bot.reply_to(message, f"⛔ {tname} (id {uid}) забанен навсегда.\nРазбанить: /unban {uid}")

@bot.message_handler(commands=["unban"])
def unban_cmd(message):
    if message.from_user.id != DEV_ID:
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
    del bans["list"][uid]
    save("bans_data.json", bans)
    bot.reply_to(message, f"🔊 id {uid} разбанен.")

@bot.message_handler(commands=["bans"])
def bans_cmd(message):
    if message.from_user.id != DEV_ID:
        return
    if not bans["list"]:
        bot.reply_to(message, "Забаненных нет. Всё чисто 🙂")
        return
    text = f"⛔ Забаненные ({len(bans['list'])}):\n\n"
    for uid, info in bans["list"].items():
        text += f"• {info['name']} (id {uid}) — с {info['date']}\n  Разбанить: /unban {uid}\n"
    bot.reply_to(message, text)

# ==================== КНОПКИ МЕНЮ ====================

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text in MAIN_MENU)
def menu_buttons(message):
    awaiting_order.discard(message.chat.id)
    awaiting_contact.pop(message.chat.id, None)
    if message.text == "💼 Заказать сайт":
        order_button(message)
        return
    if message.text == "⭐ Premium":
        if is_premium(message.from_user.id):
            if message.from_user.id == DEV_ID:
                bot.reply_to(message, "⭐ Premium: статус разработчик — навсегда.")
            else:
                bot.reply_to(message, f"⭐ Premium действует до {premium['users'][str(message.from_user.id)][:10]}.")
        else:
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton(f"Купить Premium — {SUB_PRICE_STARS} ⭐", callback_data="buy_sub"))
            bot.reply_to(message, PREMIUM_TEXT, reply_markup=kb)
        return
    if message.text == "🌐 Портфолио":
        bot.reply_to(message, PORTFOLIO_TEXT)
        return
    if message.text == "📋 Как заказать":
        bot.reply_to(message, HOW_TEXT)
        return
    if message.text == "🤖 ИИ вкл/выкл":
        uid = str(message.from_user.id)
        if is_ai_on(message.from_user.id):
            ai_settings["users"][uid] = False
            save("ai_data.json", ai_settings)
            bot.reply_to(message, "🤖 ИИ выключен. Теперь я не отвечаю на обычные сообщения — только на кнопки.\nВключить обратно: та же кнопка.")
        else:
            ai_settings["users"][uid] = True
            save("ai_data.json", ai_settings)
            bot.reply_to(message, "🤖 ИИ включён! Пиши мне что угодно — отвечу 🙂")

# ==================== ЛОВУШКА ДЛЯ БАНОВ (в конце!) ====================

@bot.message_handler(func=lambda m: is_banned(m.from_user.id))
def ignore_banned(message):
    pass

# ==================== ИИ-ЧАТ: обычные сообщения (после бан-ловушки) ====================

@bot.message_handler(func=lambda m: m.chat.type == "private" and m.text and not m.text.startswith("/"))
def ai_chat(message):
    if not is_ai_on(message.from_user.id):
        return
    text = (message.text or "").strip()
    print("Входящее в ИИ:", repr(text))
    if not text:
        return
    register_user(message.from_user)
    answer = ask_ai(message.from_user.id, text)
    if answer == "__cooldown__":
        return
    if answer is None:
        bot.reply_to(message, "🤖 ИИ пока не подключён, но заказы работают!\nЖми «💼 Заказать сайт»")
        return
    bot.send_chat_action(message.chat.id, "typing")
    if len(answer) > 3500:
        answer = answer[:3500] + "…"
    bot.reply_to(message, answer)

# ==================== ЕЖЕДНЕВНЫЙ ОТЧЁТ И ЗАПУСК ====================

REPORT_FILE = "report_data.json"
report_data = load(REPORT_FILE, {"last_report": "", "prev_total": 0})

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

def report_loop():
    while True:
        send_daily_report()
        time.sleep(600)

threading.Thread(target=report_loop, daemon=True).start()

print("Zodyx на связи! 💼 | Ключ ИИ:", "есть" if AI_API_KEY else "НЕ НАЙДЕН", "| Каталог ИИ:", "есть" if AI_FOLDER_ID else "НЕ НАЙДЕН")
print("Дебаг ключа: длина =", len(AI_API_KEY), "| начало =", AI_API_KEY[:6], "| конец =", AI_API_KEY[-4:])
print("Дебаг каталога: длина =", len(AI_FOLDER_ID), "| начало =", AI_FOLDER_ID[:6])
bot.infinity_polling()
