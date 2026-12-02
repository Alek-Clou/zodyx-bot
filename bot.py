import os
import telebot
from telebot import types

TOKEN = os.environ.get("BOT_TOKEN")

if not TOKEN:
    raise ValueError("BOT_TOKEN не найден. Проверьте переменные окружения в FadeHost.")

bot = telebot.TeleBot(TOKEN)

@bot.message_handler(commands=['start'])
def send_welcome(message):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    # <-- СЮДА напиши названия своих старых кнопок
    btn1 = types.KeyboardButton("🛍 Товары")
    btn2 = types.KeyboardButton("🎧 Поддержка")
    markup.add(btn1, btn2)

    bot.reply_to(
        message,
        "Привет! Я Zodyx-бот. Чем могу помочь?\nВыбери кнопку или напиши вопрос.",
        reply_markup=markup
    )

@bot.message_handler(func=lambda message: message.text == "🛍 Товары")
def catalog(message):
    bot.reply_to(
        message,
        "Вот наш каталог товаров:\n— пока тут пусто, но скоро появится ассортимент!"
    )

@bot.message_handler(func=lambda message: message.text == "🎧 Поддержка")
def support(message):
    bot.reply_to(
        message,
        "Напиши свой вопрос — и я отвечу. Если проблема серьёзная, опиши её подробнее."
    )

print("Zodyx на связи! 🗂")
bot.polling(none_stop=True)
