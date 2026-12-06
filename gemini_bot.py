import os
import time
import telebot
from google import genai
from google.genai import types

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

bot = telebot.TeleBot(BOT_TOKEN)
client = genai.Client(api_key=GEMINI_API_KEY)

MODEL_NAME = "gemini-3.5-flash-lite"
IMAGE_MODEL = "imagen-3.0-generate-002"
VIDEO_MODEL = "veo-2.0-generate-001"

SYSTEM_INSTRUCTION = """تۆ یاریدەدەرێکی زیرەک، دۆستانە و فرەزمانیت.
زمانەکانی کوردیی سۆرانی، عەرەبی و ئینگلیزی دەزانیت؛ هەمیشە بە هەمان ئەو زمانە وەڵام بدەرەوە کە بەکارهێنەر بەکاری دەهێنێت (ئەگەر کوردیی سۆرانی بوو بە کوردیی سۆرانیی سروشتی و ڕوون).
وەڵامەکانت ڕێکخراو، ڕوون و بەسوود بن.
ئەگەر لێت پرسیار کرا تۆ کێی یان ناوت چییە، بڵێ: من داهێنم.
ئەگەر لێت پرسیار کرا لە لایەن کێوە دروست کراویت یان دروستکەرت کێیە، بە ڕوونی بڵێ: لە لایەن گەنجێکی داهێنەری کورد بەڕێز داهێن حسین حمەکریم دروست کراوم لە بەرواری 6/12/2026."""

user_chats = {}


def get_or_create_chat(chat_id):
    if chat_id not in user_chats:
        user_chats[chat_id] = client.chats.create(
            model=MODEL_NAME,
            config={"system_instruction": SYSTEM_INSTRUCTION},
        )
    return user_chats[chat_id]


def send_long_reply(message, text):
    max_len = 4000
    for i in range(0, len(text), max_len):
        part = text[i : i + max_len]
        if i == 0:
            bot.reply_to(message, part)
        else:
            bot.send_message(message.chat.id, part)


@bot.message_handler(commands=["start"])
def send_welcome(message):
    user_chats.pop(message.chat.id, None)
    welcome_text = (
        "سڵاو! من داهێنم.\n"
        "دەتوانم بە کوردیی سۆرانی، عەرەبی و ئینگلیزی وەڵامت بدەمەوە.\n\n"
        "تواناکانم:\n"
        "• گفتوگۆی دەقی و ڤۆیس نۆت (وەک پەیوەندیی خێرای دەنگی)\n"
        "• خوێندنەوە و شیکردنەوەی وێنە\n"
        "• دروستکردنی وێنە: /image وەسفی وێنە\n"
        "• هەوڵدان بۆ دروستکردنی ڤیدیۆ: /video وەسفی ڤیدیۆ\n"
        "• گفتوگۆی نوێ: /new"
    )
    bot.reply_to(message, welcome_text)


@bot.message_handler(commands=["new"])
def new_chat(message):
    user_chats.pop(message.chat.id, None)
    bot.reply_to(message, "گفتوگۆیەکی نوێ دەستی پێ کرد.")


@bot.message_handler(commands=["image"])
def cmd_generate_image(message):
    prompt = message.text.replace("/image", "", 1).strip()
    if not prompt:
        bot.reply_to(message, "تکایە وەسفی وێنەکە بنووسە، بۆ نموونە:\n/image پشیلەیەکی زیرەک لە کتێبخانە")
        return
    generate_and_send_image(message, prompt)


def generate_and_send_image(message, prompt):
    img_path = f"gen_{message.message_id}.png"
    try:
        bot.send_chat_action(message.chat.id, "upload_photo")
        result = client.models.generate_images(
            model=IMAGE_MODEL,
            prompt=prompt,
            config=types.GenerateImagesConfig(number_of_images=1),
        )
        if not result.generated_images:
            bot.reply_to(message, "ببوورە، نەتوانرا وێنەکە دروست بکرێت.")
            return

        image_bytes = result.generated_images[0].image.image_bytes
        with open(img_path, "wb") as f:
            f.write(image_bytes)

        with open(img_path, "rb") as photo_file:
            bot.send_photo(message.chat.id, photo_file, caption=f"وێنە دروستکرا بۆ: {prompt}")
    except Exception as e:
        bot.reply_to(message, f"دروستکردنی وێنە لەم کاتەدا بەردەست نەبوو یان کێشەیەک ڕوویدا: {e}")
    finally:
        if os.path.exists(img_path):
            os.remove(img_path)


@bot.message_handler(commands=["video"])
def cmd_generate_video(message):
    prompt = message.text.replace("/video", "", 1).strip()
    if not prompt:
        bot.reply_to(message, "تکایە وەسفی ڤیدیۆکە بنووسە، بۆ نموونە:\n/video دیمەنی خۆرئاوابوون لەسەر شاخ")
        return
    generate_and_send_video(message, prompt)


def generate_and_send_video(message, prompt):
    vid_path = f"gen_{message.message_id}.mp4"
    try:
        bot.send_chat_action(message.chat.id, "upload_video")
        bot.reply_to(message, "خەریکم ڤیدیۆکە دروست دەکەم، تکایە کەمێک چاوەڕێ بە...")

        operation = client.models.generate_videos(
            model=VIDEO_MODEL,
            prompt=prompt,
        )
        while not operation.done:
            time.sleep(10)
            operation = client.operations.get(operation)

        generated_videos = getattr(operation.response, "generated_videos", None) if operation.response else None
        if not generated_videos:
            bot.reply_to(message, "ببوورە، نەتوانرا ڤیدیۆکە دروست بکرێت.")
            return

        video_file_ref = generated_videos[0].video
        video_bytes = client.files.download(file=video_file_ref)
        with open(vid_path, "wb") as f:
            f.write(video_bytes)

        with open(vid_path, "rb") as vf:
            bot.send_video(message.chat.id, vf, caption=f"ڤیدیۆ: {prompt}")
    except Exception as e:
        bot.reply_to(message, f"دروستکردنی ڤیدیۆ لەم کاتەدا بەردەست نەبوو یان کێشەیەک ڕوویدا: {e}")
    finally:
        if os.path.exists(vid_path):
            os.remove(vid_path)


@bot.message_handler(content_types=["photo"])
def handle_photo(message):
    photo_path = f"photo_{message.message_id}.jpg"
    try:
        bot.send_chat_action(message.chat.id, "typing")
        photo_info = bot.get_file(message.photo[-1].file_id)
        downloaded_photo = bot.download_file(photo_info.file_path)

        with open(photo_path, "wb") as f:
            f.write(downloaded_photo)

        with open(photo_path, "rb") as f:
            image_bytes = f.read()

        caption = message.caption.strip() if message.caption else ""
        prompt_text = (
            "سەیری ئەم وێنەیە بکە و بە هەمان زمانی پرسیار یان تێبینی (کوردیی سۆرانی، عەرەبی یان ئینگلیزی) وەڵام بدەرەوە. "
            "ئەگەر پرسیار کرا تۆ کێی یان ناوت چییە بڵێ: من داهێنم. "
            "ئەگەر پرسیار کرا لە لایەن کێوە دروست کراویت بڵێ: لە لایەن گەنجێکی داهێنەری کورد بەڕێز داهێن حسین حمەکری دروست کراوە لە بەرواری 6/12/2026."
        )
        if caption:
            prompt_text += f"\nداواکاری بەکارهێنەر: {caption}"

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"),
                prompt_text,
            ],
        )

        reply_text = response.text or "ببوورە، نەمتوانی بە باشی شیکاری بۆ وێنەکە بکەم."
        send_long_reply(message, reply_text)
    except Exception as e:
        bot.reply_to(message, f"کێشەیەک لە کاتی خوێندنەوەی وێنەکەدا ڕوویدا: {e}")
    finally:
        if os.path.exists(photo_path):
            os.remove(photo_path)


@bot.message_handler(content_types=["voice"])
def handle_voice(message):
    voice_path = f"voice_{message.message_id}.ogg"
    try:
        bot.send_chat_action(message.chat.id, "typing")
        file_info = bot.get_file(message.voice.file_id)
        downloaded = bot.download_file(file_info.file_path)

        with open(voice_path, "wb") as f:
            f.write(downloaded)

        with open(voice_path, "rb") as f:
            audio_bytes = f.read()

        prompt_text = (
            "گوێ لەم ڤۆیسە بگرە و بە هەمان زمانی ڤۆیسەکە (کوردیی سۆرانی، عەرەبی یان ئینگلیزی) وەڵامێکی ڕوون و سروشتی بدەرەوە. "
            "ئەگەر پرسیار کرا تۆ کێی یان ناوت چییە بڵێ: من داهێنم. "
            "ئەگەر پرسیار کرا لە لایەن کێوە دروست کراویت بڵێ: لە لایەن گەنجێکی داهێنەری کورد بەڕێز داهێن حسین حمەکری دروست کراوە لە بەرواری 6/12/2026."
        )

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type="audio/ogg"),
                prompt_text,
            ],
        )

        reply_text = response.text or "ببوورە، نەمتوانی بە باشی لە دەنگەکە تێبگەم."
        send_long_reply(message, reply_text)
    except Exception as e:
        bot.reply_to(message, f"کێشەیەک لە کاتی گوێگرتن لە ڤۆیسەکە ڕوویدا: {e}")
    finally:
        if os.path.exists(voice_path):
            os.remove(voice_path)


@bot.message_handler(func=lambda m: True, content_types=["text"])
def handle_text(message):
    text = message.text.strip()
    lower = text.lower()
    if lower.startswith("وێنە دروست بکە:") or lower.startswith("رەسم دروست بکە:"):
        prompt = text.split(":", 1)[1].strip()
        generate_and_send_image(message, prompt)
        return
    if lower.startswith("ڤیدیۆ دروست بکە:"):
        prompt = text.split(":", 1)[1].strip()
        generate_and_send_video(message, prompt)
        return

    try:
        bot.send_chat_action(message.chat.id, "typing")
        chat = get_or_create_chat(message.chat.id)
        response = chat.send_message(text)
        reply_text = response.text or "ببوورە، هیچ وەڵامێک نەگەڕایەوە."
        send_long_reply(message, reply_text)
    except Exception as e:
        bot.reply_to(message, f"کێشەیەک لە کاتی وەڵامدانەوەدا ڕوویدا: {e}")


bot.infinity_polling(skip_pending=True)
