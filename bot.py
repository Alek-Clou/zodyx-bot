import os
import telebot
from telebot import types

TOKEN = os.environ.get("BOT_TOKEN")

if not TOKEN:
    raise ValueError("BOT_TOKEN не найден. Проверьте переменные окружения в FadeHost.")

bot = telebot.TeleBot(TOKEN)

# Подписки хранятся в памяти: после перезапуска сбросятся.
# Для старта нормально, дальше можно подключить базу.
premium_users = set()
pending_payment = set()

@bot.message_handler(commands=['start'])
def send_welcome(message):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    btn1 = types.KeyboardButton("🤖 Премиум")
    btn2 = types.KeyboardButton("❓ Помощь")
    markup.add(btn1, btn2)

    bot.reply_to(
        message,
        "Привет! Я Zodyx-бот. Чем могу помочь?\nВыбери кнопку или напиши /help.",
        reply_markup=markup
    )

@bot.message_handler(commands=['help'])
def help_cmd(message):
    bot.reply_to(
        message,
        "Мои команды:\n"
        "/start — открыть меню\n"
        "/help — список команд\n"
        "/premium — про премиум-подписку\n"
        "/buypremium — оформить премиум\n"
        "/status — твоя подписка"
    )

@bot.message_handler(commands=['premium'])
def premium_cmd(message):
    if message.from_user.id in premium_users:
        bot.reply_to(message, "У тебя уже активен премиум! ⭐ Все команды доступны без ограничений.")
    else:
        bot.reply_to(
            message,
            "⭐ Премиум-подписка даёт:\n"
            "— доступ ко всем командам без ограничений\n"
            "— приоритетную обработку запросов\n\n"
            "Оформить: /buypremium"
        )

@bot.message_handler(commands=['buypremium'])
def buypremium_cmd(message):
    pending_payment.add(message.from_user.id)
    bot.reply_to(
        message,
        "Оформление премиума:\n"
        "— цена: 199 ₽/мес\n"
        "— оплата: переведи сумму и пришли сюда номер транзакции\n\n"
        "Напиши «оплачено», когда переведёшь деньги."
    )

@bot.message_handler(commands=['status'])
def status_cmd(message):
    if message.from_user.id in premium_users:
        bot.reply_to(message, "Твой статус: ⭐ Премиум активен.")
    else:
        bot.reply_to(message, "Твой статус: обычный пользователь. Премиум: /premium")

# Твои кнопки из этого чата — ровно те же тексты, что были раньше
@bot.message_handler(func=lambda m: m.text == "🤖 Премиум")
def premium_btn(message):
    premium_cmd(message)

@bot.message_handler(func=lambda m: m.text == "❓ Помощь")
def help_btn(message):
    bot.reply_to(
        message,
        "Я умею отвечать на вопросы, помогать с кодом и подсказывать идеи.\nНапиши, что нужно — помогу!"
    )

@bot.message_handler(func=lambda m: m.text and m.text.lower() == "оплачено")
def paid(message):
    if message.from_user.id in pending_payment:
        pending_payment.discard(message.from_user.id)
        premium_users.add(message.from_user.id)
        bot.reply_to(message, "Спасибо! Премиум активирован ⭐ Проверить статус: /status")
    else:
        bot.reply_to(message, "Сначала оформи подписку: /buypremium")

print("Zodyx на связи! 🗂")
bot.polling(none_stop=True)
