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
    btn1 = types.KeyboardButton("🤖 Премиум")
    btn2 = types.KeyboardButton("❓ Помощь")
    markup.add(btn1, btn2)
    
    bot.reply_to(
        message,
        "Привет! Я Zodyx-бот. Чем могу помочь?\nВыбери кнопку или напиши вопрос.",
        reply_markup=markup
    )

@bot.message_handler(func=lambda message: message.text == "🤖 Премиум")
def premium_info(message):
    bot.reply_to(
        message,
        "Премиум даёт доступ ко всем командам без ограничений и приоритетную обработку запросов.\nХочешь оформить?"
    )

@bot.message_handler(func=lambda message: message.text == "❓ Помощь")
def help_info(message):
    bot.reply_to(
        message,
        "Я умею отвечать на вопросы, помогать с кодом и подсказывать идеи.\nНапиши, что нужно — помогу!"
    )

print("Zodyx на связи! 🗂")
bot.polling(none_stop=True)
