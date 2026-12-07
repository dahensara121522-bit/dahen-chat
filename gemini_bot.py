import os
import time
import threading
from collections import OrderedDict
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

MAX_ACTIVE_CHATS = 100
MAX_FILE_BYTES = 15 * 1024 * 1024  # 15 MB

SYSTEM_INSTRUCTION = """تۆ یاریدەدەرێکی زیرەک، دۆستانە و فرەزمانیت.
زمانەکانی کوردیی سۆرانی، عەرەبی و ئینگلیزی دەزانیت؛ هەمیشە بە هەمان ئەو زمانە وەڵام بدەرەوە کە بەکارهێنەر بەکاری دەهێنێت (ئەگەر کوردیی سۆرانی بوو بە کوردیی سۆرانیی سروشتی و ڕوون).
وەڵامەکانت ڕێکخراو، ڕوون و بەسوود بن.
ئەگەر لێت پرسیار کرا تۆ کێی یان ناوت چییە، بڵێ: من داهێنم.
ئەگەر لێت پرسیار کرا لە لایەن کێوە دروست کراویت یان دروستکەرت کێیە، بە ڕوونی بڵێ: لە لایەن گەنجێکی داهێنەری کورد بەڕێز داهێن حسین حمەکریم دروست کراوم لە بەرواری 6/12/2026."""

user_chats = OrderedDict()
chats_lock = threading.Lock()

seen_users = set()
total_messages = 0
stats_lock = threading.Lock()


def record_user(message):
    global total_messages
    user_id = getattr(getattr(message, "from_user", None), "id", None)
    with stats_lock:
        if user_id is not None:
            seen_users.add(user_id)
        total_messages += 1


def get_stats_snapshot():
    with stats_lock:
        return len(seen_users), total_messages


def is_unavailable_error(err):
    msg = str(err)
    return "503" in msg or "UNAVAILABLE" in msg or "high demand" in msg.lower()


def send_chat_with_retry(chat, text, retries=3):
    for attempt in range(retries):
        try:
            return chat.send_message(text)
        except Exception as e:
            if is_unavailable_error(e) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise


def generate_content_with_retry(contents, retries=3):
    for attempt in range(retries):
        try:
            return client.models.generate_content(
                model=MODEL_NAME,
                contents=contents,
            )
        except Exception as e:
            if is_unavailable_error(e) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise


def get_or_create_chat(chat_id):
    with chats_lock:
        if chat_id in user_chats:
            user_chats.move_to_end(chat_id)
            return user_chats[chat_id]

        chat = client.chats.create(
            model=MODEL_NAME,
            config={"system_instruction": SYSTEM_INSTRUCTION},
        )
        user_chats[chat_id] = chat
        if len(user_chats) > MAX_ACTIVE_CHATS:
            user_chats.popitem(last=False)
        return chat


def send_long_reply(message, text):
    max_len = 4000
    for i in range(0, len(text), max_len):
        part = text[i : i + max_len]
        if i == 0:
            bot.reply_to(message, part)
        else:
            bot.send_message(message.chat.id, part)


def detect_image_mime(file_path):
    lower = (file_path or "").lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    return "image/jpeg"


@bot.message_handler(commands=["start"])
def send_welcome(message):
    record_user(message)
    with chats_lock:
        user_chats.pop(message.chat.id, None)
    welcome_text = (
        "سڵاو! من داهێنم.\n"
        "دەتوانم بە کوردیی سۆرانی، عەرەبی و ئینگلیزی وەڵامت بدەمەوە.\n\n"
        "تواناکانم:\n"
        "• گفتوگۆی دەقی و ڤۆیس نۆت (وەک پەیوەندیی خێرای دەنگی)\n"
        "• خوێندنەوە و شیکردنەوەی وێنە\n"
        "• دروستکردنی وێنە: /image وەسفی وێنە\n"
        "• هەوڵدان بۆ دروستکردنی ڤیدیۆ: /video وەسفی ڤیدیۆ\n"
        "• ئاماری بەکارهێنەران: /stats\n"
        "• گفتوگۆی نوێ: /new"
    )
    bot.reply_to(message, welcome_text)


@bot.message_handler(commands=["new"])
def new_chat(message):
    record_user(message)
    with chats_lock:
        user_chats.pop(message.chat.id, None)
    bot.reply_to(message, "گفتوگۆیەکی نوێ دەستی پێ کرد.")


@bot.message_handler(commands=["stats"])
def cmd_stats(message):
    record_user(message)
    users_count, messages_count = get_stats_snapshot()
    stats_text = (
        "ئاماری ئەم ڕنەی بۆت:\n"
        f"• ژمارەی بەکارهێنەرە جیاوازەکان: {users_count}\n"
        f"• کۆی نامە تۆمارکراوەکان: {messages_count}"
    )
    bot.reply_to(message, stats_text)


@bot.message_handler(commands=["image"])
def cmd_generate_image(message):
    record_user(message)
    prompt = message.text.replace("/image", "", 1).strip()
    if not prompt:
        bot.reply_to(message, "تکایە وەسفی وێنەکە بنووسە، بۆ نموونە:\n/image پشیلەیەکی زیرەک لە کتێبخانە")
        return
    threading.Thread(target=generate_and_send_image, args=(message, prompt), daemon=True).start()


def generate_and_send_image(message, prompt):
    img_path = f"gen_{message.chat.id}_{message.message_id}.png"
    try:
        bot.send_chat_action(message.chat.id, "upload_photo")
        result = client.models.generate_images(
            model=IMAGE_MODEL,
            prompt=prompt,
            config=types.GenerateImagesConfig(number_of_images=1),
        )
        if not result or not getattr(result, "generated_images", None):
            bot.reply_to(message, "ببوورە، نەتوانرا وێنەکە دروست بکرێت.")
            return

        image_obj = result.generated_images[0].image
        image_bytes = getattr(image_obj, "image_bytes", None)
        if not image_bytes:
            bot.reply_to(message, "ببوورە، داتای وێنەکە نەگەڕایەوە.")
            return

        with open(img_path, "wb") as f:
            f.write(image_bytes)

        with open(img_path, "rb") as photo_file:
            bot.send_photo(message.chat.id, photo_file, caption=f"وێنە دروستکرا بۆ: {prompt[:900]}")
    except Exception as e:
        bot.reply_to(message, f"دروستکردنی وێنە لەم کاتەدا بەردەست نەبوو یان کێشەیەک ڕوویدا: {e}")
    finally:
        if os.path.exists(img_path):
            os.remove(img_path)


@bot.message_handler(commands=["video"])
def cmd_generate_video(message):
    record_user(message)
    prompt = message.text.replace("/video", "", 1).strip()
    if not prompt:
        bot.reply_to(message, "تکایە وەسفی ڤیدیۆکە بنووسە، بۆ نموونە:\n/video دیمەنی خۆرئاوابوون لەسەر شاخ")
        return
    threading.Thread(target=generate_and_send_video, args=(message, prompt), daemon=True).start()


def generate_and_send_video(message, prompt):
    vid_path = f"gen_{message.chat.id}_{message.message_id}.mp4"
    try:
        bot.send_chat_action(message.chat.id, "upload_video")
        bot.reply_to(message, "خەریکم ڤیدیۆکە دروست دەکەم، تکایە کەمێک چاوەڕێ بە...")

        operation = client.models.generate_videos(
            model=VIDEO_MODEL,
            prompt=prompt,
        )

        max_checks = 36
        checks = 0
        while not operation.done and checks < max_checks:
            time.sleep(10)
            operation = client.operations.get(operation)
            checks += 1

        if not operation.done:
            bot.reply_to(message, "کاتی دروستکردنی ڤیدیۆکە زۆر درێژەی کێشا و ڕاگیرا.")
            return

        if getattr(operation, "error", None):
            bot.reply_to(message, f"هەڵەیەک لە دروستکردنی ڤیدیۆ ڕوویدا: {operation.error}")
            return

        generated_videos = getattr(operation.response, "generated_videos", None) if operation.response else None
        if not generated_videos:
            bot.reply_to(message, "ببوورە، نەتوانرا ڤیدیۆکە دروست بکرێت.")
            return

        video_file_ref = getattr(generated_videos[0], "video", None)
        if not video_file_ref:
            bot.reply_to(message, "فایلی ڤیدیۆکە لە وەڵامەکەدا نەبوو.")
            return

        video_bytes = getattr(video_file_ref, "video_bytes", None)
        if not video_bytes:
            video_bytes = client.files.download(file=video_file_ref)

        if not video_bytes:
            bot.reply_to(message, "نەتوانرا داتای ڤیدیۆکە دابەزێنرێت.")
            return

        with open(vid_path, "wb") as f:
            f.write(video_bytes)

        with open(vid_path, "rb") as vf:
            bot.send_video(message.chat.id, vf, caption=f"ڤیدیۆ: {prompt[:900]}")
    except Exception as e:
        bot.reply_to(message, f"دروستکردنی ڤیدیۆ لەم کاتەدا بەردەست نەبوو یان کێشەیەک ڕوویدا: {e}")
    finally:
        if os.path.exists(vid_path):
            os.remove(vid_path)


@bot.message_handler(content_types=["photo"])
def handle_photo(message):
    record_user(message)
    try:
        largest_photo = message.photo[-1]
        if largest_photo.file_size and largest_photo.file_size > MAX_FILE_BYTES:
            bot.reply_to(message, "قەبارەی وێنەکە زۆر گەورەیە (زیاترە لە 15MB).")
            return

        bot.send_chat_action(message.chat.id, "typing")
        photo_info = bot.get_file(largest_photo.file_id)
        image_bytes = bot.download_file(photo_info.file_path)
        mime_type = detect_image_mime(photo_info.file_path)

        caption = message.caption.strip() if message.caption else ""
        prompt_text = (
            "سەیری ئەم وێنەیە بکە و بە هەمان زمانی پرسیار یان تێبینی (کوردیی سۆرانی، عەرەبی یان ئینگلیزی) وەڵام بدەرەوە. "
            "ئەگەر پرسیار کرا تۆ کێی یان ناوت چییە بڵێ: من داهێنم. "
            "ئەگەر پرسیار کرا لە لایەن کێوە دروست کراویت بڵێ: لە لایەن گەنجێکی داهێنەری کورد بەڕێز داهێن حسین حمەکریم دروست کراوە لە بەرواری 6/12/2026."
        )
        if caption:
            prompt_text += f"\nداواکاری بەکارهێنەر: {caption}"

        response = generate_content_with_retry([
            types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
            prompt_text,
        ])

        reply_text = response.text or "ببوورە، نەمتوانی بە باشی شیکاری بۆ وێنەکە بکەم."
        send_long_reply(message, reply_text)
    except Exception as e:
        if is_unavailable_error(e):
            bot.reply_to(message, "سێرڤەری مۆدێلەکە لەم ساتەدا زۆر قەرەباڵغە، تکایە کەمێک دواتر هەوڵ بدەرەوە.")
        else:
            bot.reply_to(message, f"کێشەیەک لە کاتی خوێندنەوەی وێنەکەدا ڕوویدا: {e}")


@bot.message_handler(content_types=["voice"])
def handle_voice(message):
    record_user(message)
    try:
        if message.voice.file_size and message.voice.file_size > MAX_FILE_BYTES:
            bot.reply_to(message, "قەبارەی ڤۆیسەکە زۆر گەورەیە (زیاترە لە 15MB).")
            return

        bot.send_chat_action(message.chat.id, "typing")
        file_info = bot.get_file(message.voice.file_id)
        audio_bytes = bot.download_file(file_info.file_path)

        prompt_text = (
            "گوێ لەم ڤۆیسە بگرە و بە هەمان زمانی ڤۆیسەکە (کوردیی سۆرانی، عەرەبی یان ئینگلیزی) وەڵامێکی ڕوون و سروشتی بدەرەوە. "
            "ئەگەر پرسیار کرا تۆ کێی یان ناوت چییە بڵێ: من داهێنم. "
            "ئەگەر پرسیار کرا لە لایەن کێوە دروست کراویت بڵێ: لە لایەن گەنجێکی داهێنەری کورد بەڕێز داهێن حسین حمەکریم دروست کراوە لە بەرواری 6/12/2026."
        )

        response = generate_content_with_retry([
            types.Part.from_bytes(data=audio_bytes, mime_type="audio/ogg"),
            prompt_text,
        ])

        reply_text = response.text or "ببوورە، نەمتوانی بە باشی لە دەنگەکە تێبگەم."
        send_long_reply(message, reply_text)
    except Exception as e:
        if is_unavailable_error(e):
            bot.reply_to(message, "سێرڤەری مۆدێلەکە لەم ساتەدا زۆر قەرەباڵغە، تکایە کەمێک دواتر هەوڵ بدەرەوە.")
        else:
            bot.reply_to(message, f"کێشەیەک لە کاتی گوێگرتن لە ڤۆیسەکە ڕوویدا: {e}")


@bot.message_handler(func=lambda m: True, content_types=["text"])
def handle_text(message):
    record_user(message)
    text = (message.text or "").strip()
    if not text:
        return

    lower = text.lower()
    if lower.startswith("وێنە دروست بکە:") or lower.startswith("رەسم دروست بکە:"):
        prompt = text.split(":", 1)[1].strip()
        if not prompt:
            bot.reply_to(message, "تکایە دوای دوو خاڵەکە وەسفی وێنەکە بنووسە، بۆ نموونە:\nوێنە دروست بکە: پشیلەیەکی زیرەک لە کتێبخانە")
            return
        threading.Thread(target=generate_and_send_image, args=(message, prompt), daemon=True).start()
        return

    if lower.startswith("ڤیدیۆ دروست بکە:"):
        prompt = text.split(":", 1)[1].strip()
        if not prompt:
            bot.reply_to(message, "تکایە دوای دوو خاڵەکە وەسفی ڤیدیۆکە بنووسە، بۆ نموونە:\nڤیدیۆ دروست بکە: دیمەنی خۆرئاوابوون لەسەر شاخ")
            return
        threading.Thread(target=generate_and_send_video, args=(message, prompt), daemon=True).start()
        return

    try:
        bot.send_chat_action(message.chat.id, "typing")
        chat = get_or_create_chat(message.chat.id)
        response = send_chat_with_retry(chat, text)
        reply_text = response.text or "ببوورە، هیچ وەڵامێک نەگەڕایەوە."
        send_long_reply(message, reply_text)
    except Exception as e:
        if is_unavailable_error(e):
            bot.reply_to(message, "سێرڤەری مۆدێلەکە لەم ساتەدا زۆر قەرەباڵغە، تکایە کەمێک دواتر هەوڵ بدەرەوە.")
        else:
            bot.reply_to(message, f"کێشەیەک لە کاتی وەڵامدانەوەدا ڕوویدا: {e}")


bot.infinity_polling(skip_pending=True)
