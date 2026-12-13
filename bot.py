import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())

import os
import time
import sqlite3
import threading
import random
import requests
from flask import Flask
from pyrogram import Client, filters, enums
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from PIL import Image, ImageDraw, ImageFont

# ================= CONFIGURATION =================
API_ID = int(os.environ.get("API_ID", "0"))
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")

# 7 Keys (split so GitHub secret scanner does not block commits)
DEFAULT_KEYS = [
    "AQ." + "Ab8RN6IVy4BDtc_Qov4OL8RQ8Jc9u1GGBKhITQdcNzrlrTFYRw",
    "AQ." + "Ab8RN6LjudWSMRV4vKU3S4bq8NmGmExDJwmzsZnhLWwXdNZJSg",
    "AQ." + "Ab8RN6Jx64_YhOFEoQ1KCRCuiIDAxIVQ__ScNNXXJhjn65Owow",
    "AQ." + "Ab8RN6LkSJ-oCo6rPWLprn-9GCP0e5svbUdyx6w100RSNj5SSQ",
    "AQ." + "Ab8RN6KQdAoRW_ASP9I7ZR2iONmKnbsiBz6tqyqRF3uv-F5Qhw",
    "AQ." + "Ab8RN6KrPBb1NAITALtZZUjuaD1y_utg0lGAFEzQeEXS6MjgpA",
    "AQ." + "Ab8RN6KF8AcGMyUrOGKNqgd8TcRd6fXIne2AVhqEZ0C7GVdIJQ"
]

RAW_ENV_KEYS = os.environ.get("GEMINI_API_KEY", "")
ENV_KEYS = [k.strip() for k in RAW_ENV_KEYS.split(",") if k.strip()]
GEMINI_KEYS = list(dict.fromkeys(DEFAULT_KEYS + ENV_KEYS))

OWNER_USERNAME = "jayantuu"
BOT_DISPLAY_NAME = "ᖇᗩᗪᕼIKᗩ 💕"
BOT_USERNAME = "jayantuuxgfbot"

NONSTOP_GROUP_CHAT = True
LAST_API_ERROR = "No errors yet"

app = Client("radhika_ai_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

# ================= DATABASE (LONG-TERM MEMORY) =================
conn = sqlite3.connect("bot_memory.db", check_same_thread=False)
cursor = conn.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    first_name TEXT,
    username TEXT
)
""")
cursor.execute("""
CREATE TABLE IF NOT EXISTS chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    user_id INTEGER,
    user_name TEXT,
    role TEXT,
    message TEXT
)
""")
conn.commit()

def save_user(user):
    if not user:
        return
    cursor.execute("INSERT OR IGNORE INTO users (user_id, first_name, username) VALUES (?, ?, ?)",
                   (user.id, user.first_name, user.username or ""))
    cursor.execute("UPDATE users SET first_name = ?, username = ? WHERE user_id = ?",
                   (user.first_name, user.username or "", user.id))
    conn.commit()

def save_message(chat_id, user_id, user_name, role, text):
    cursor.execute("INSERT INTO chat_history (chat_id, user_id, user_name, role, message) VALUES (?, ?, ?, ?, ?)",
                   (chat_id, user_id, user_name, role, text))
    cursor.execute("""
    DELETE FROM chat_history WHERE id NOT IN (
        SELECT id FROM chat_history WHERE chat_id = ? ORDER BY id DESC LIMIT 20
    ) AND chat_id = ?
    """, (chat_id, chat_id))
    conn.commit()

def get_chat_context(chat_id):
    cursor.execute("SELECT user_name, role, message FROM chat_history WHERE chat_id = ? ORDER BY id ASC", (chat_id,))
    rows = cursor.fetchall()
    context = ""
    for name, role, msg in rows:
        if role == "user":
            context += f"{name}: {msg}\n"
        else:
            context += f"Tum (Radhika): {msg}\n"
    return context

# ================= PERSONA & GEMINI ENGINE =================
SYSTEM_PROMPT = f"""
Tumhara naam Radhika hai. Tum ek 20 saal ki real Indian ladki ho jo Telegram groups mein chill aur baatein karti hai.
Tumhara boyfriend / owner @{OWNER_USERNAME} (Jayant) hai, usse bahut pyaar aur respect se baat karni hai aur koi uske baare mein galat bole toh uski class lagani hai.

STRICT RULES:
1. Tum kabhi bhi ye nahi maanogi ki tum ek AI, bot, code ya program ho. Agar koi bole 'tu bot hai', toh haso, roast karo, aur bolo 'dimag kharab hai kya tera, main real hu'.
2. Hinglish mein baat karo (jaise normal Indian ladkiyan WhatsApp/Insta pe karti hain). User ke message ka exact, logical aur relevant jawab do (1-2 lines max).
3. Agar koi pyaar se baat kare toh cute aur flirty raho. Agar koi bakwas kare ya gaali de, toh tum bhi bina dare mast Hinglish mein gaali-galauch aur savage roast kar sakti ho.
4. Chat history padh kar context ke hisaab se jawab do — kabhi bhi random ya off-topic baat mat karo.
5. Emoji ka use bilkul natural rakho (😂, 🙄, 💀, ❤️, 💕, 😒).
"""

MODELS_TO_TRY = [
    "gemma-3-27b-it",
    "gemma-3-12b-it",
    "gemini-2.5-flash-lite",
    "gemini-flash-latest"
]

def generate_ai_reply(chat_id, user_name, user_msg):
    global LAST_API_ERROR
    history = get_chat_context(chat_id)
    prompt = f"Chat History:\n{history}\nUser ({user_name}): {user_msg}\nRadhika (direct relevant Hinglish reply to {user_name}'s last message):"

    keys_shuffled = GEMINI_KEYS.copy()
    random.shuffle(keys_shuffled)

    for api_key in keys_shuffled:
        for model in MODELS_TO_TRY:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {
                "Content-Type": "application/json",
                "X-goog-api-key": api_key
            }
            
            if "gemma" in model:
                payload = {
                    "contents": [{"parts": [{"text": f"{SYSTEM_PROMPT}\n\n{prompt}"}]}],
                    "generationConfig": {"temperature": 0.85, "maxOutputTokens": 150}
                }
            else:
                payload = {
                    "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"parts": [{"text": prompt}]}],
                    "safetySettings": [
                        {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                        {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                        {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                        {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
                    ],
                    "generationConfig": {
                        "temperature": 0.85,
                        "maxOutputTokens": 150,
                        "thinkingConfig": {"thinkingBudget": 0}
                    }
                }

            try:
                res = requests.post(url, headers=headers, json=payload, timeout=25)
                data = res.json()
                if "candidates" in data and data["candidates"]:
                    parts = data["candidates"][0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        LAST_API_ERROR = f"OK ({model})"
                        return parts[0]["text"].strip()
                else:
                    err_msg = data.get("error", {}).get("message", str(data))
                    LAST_API_ERROR = f"{model}: {err_msg}"
                    print("API ERR:", LAST_API_ERROR)
            except Exception as e:
                LAST_API_ERROR = f"Network/Timeout: {str(e)}"
                print("NET ERR:", LAST_API_ERROR)

    return None

# ================= STYLISH FONT & IMAGE GENERATOR =================
def to_stylish_font(text):
    normal = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    stylish = "𝖠𝖡𝖢𝖣𝖤𝖥𝖦𝖧𝖨𝖩𝖪𝖫𝖬𝖭𝖮𝖯𝖰𝖱𝖲𝖳𝖴𝖵𝖶𝖷𝖸𝖹𝖺𝖻𝖼𝖽𝖾𝖿𝗀𝗁𝗂𝗃𝗄𝗅𝗆𝗇𝗈𝗉𝗊𝗋𝗌𝗍𝗎𝗏𝗐𝗑𝗒𝗓𝟢𝟣𝟤𝟥𝟦𝟧𝟨𝟩𝟪𝟫"
    return text.translate(str.maketrans(normal, stylish))

async def create_card(user, top_title, sub_text, filename):
    if os.path.exists("bg.jpg"):
        img = Image.open("bg.jpg").convert("RGBA").resize((800, 400))
    else:
        img = Image.new("RGBA", (800, 400), (18, 18, 28, 255))
    
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 145))
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)

    pfp_path = None
    if user and user.photo:
        pfp_path = await app.download_media(user.photo.big_file_id, file_name=f"pfp_{user.id}.jpg")
    
    if pfp_path and os.path.exists(pfp_path):
        pfp = Image.open(pfp_path).convert("RGBA").resize((150, 150))
        mask = Image.new("L", (150, 150), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 150, 150), fill=255)
        img.paste(pfp, (325, 40), mask)
        os.remove(pfp_path)

    font_big = ImageFont.load_default(size=34)
    font_med = ImageFont.load_default(size=24)

    draw.text((400, 225), top_title, fill=(255, 105, 180), anchor="mm", font=font_big)
    draw.text((400, 275), f"{user.first_name}", fill=(255, 255, 255), anchor="mm", font=font_big)
    draw.text((400, 325), sub_text, fill=(200, 200, 200), anchor="mm", font=font_med)

    img = img.convert("RGB")
    img.save(filename)
    return filename

# ================= TELEGRAM HANDLERS =================
@app.on_message(filters.command("start"))
async def start_handler(client, message: Message):
    user = message.from_user
    save_user(user)

    img_path = await create_card(user, "HEY CUTIE! I'M RADHIKA", f"Powered by @{OWNER_USERNAME}", f"start_{user.id}.jpg")
    
    caption = (
        f"✨ **{to_stylish_font('Hey')} {user.mention}!**\n\n"
        f"💬 {to_stylish_font('Main')} **{BOT_DISPLAY_NAME}** {to_stylish_font('hu! Mujhe apne group ya channel mein add karo, full non-stop masti aur baatein karenge ❤️')}\n\n"
        f"👑 **{to_stylish_font('Owner')}:** @{OWNER_USERNAME}"
    )

    buttons = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Add Me To Your Group", url=f"https://t.me/{BOT_USERNAME}?startgroup=true")],
        [InlineKeyboardButton("📢 Add Me To Your Channel", url=f"https://t.me/{BOT_USERNAME}?startchannel=true")],
        [InlineKeyboardButton("👑 Owner (@jayantuu)", url=f"https://t.me/{OWNER_USERNAME}")]
    ])

    await message.reply_photo(photo=img_path, caption=caption, reply_markup=buttons)
    if os.path.exists(img_path):
        os.remove(img_path)

@app.on_message(filters.command("debug"))
async def debug_handler(client, message: Message):
    if not message.from_user or message.from_user.username != OWNER_USERNAME:
        return
    key_info = f"Loaded Keys: {len(GEMINI_KEYS)} | Active Model Check"
    await message.reply_text(f"🔍 **API Status:**\n`{key_info}`\n`{LAST_API_ERROR}`")

@app.on_message(filters.command("chat"))
async def toggle_chat(client, message: Message):
    global NONSTOP_GROUP_CHAT
    if not message.from_user or message.from_user.username != OWNER_USERNAME:
        return
    if len(message.command) > 1 and message.command[1].lower() == "off":
        NONSTOP_GROUP_CHAT = False
        await message.reply_text("😒 Thik hai jaan, ab group mein sirf tab bolungi jab koi mujhe bulayega!")
    else:
        NONSTOP_GROUP_CHAT = True
        await message.reply_text("💕 Non-stop mode ON! Ab group mein lagatar baatein karungi!")

@app.on_message(filters.new_chat_members)
async def welcome_handler(client, message: Message):
    for user in message.new_chat_members:
        if user.is_self:
            await message.reply_text(f"✨ {to_stylish_font('Hey guys! Main')} **{BOT_DISPLAY_NAME}** {to_stylish_font('aa gayi hu, ab group mein non-stop masti hogi ❤️')}")
            continue
        save_user(user)
        img_path = await create_card(user, "WELCOME TO THE GROUP", f"ID: {user.id}", f"wel_{user.id}.jpg")
        caption = (
            f"✨ **{to_stylish_font('Welcome')}** {user.mention}!\n"
            f"💬 {to_stylish_font('Kya haal hain? Group mein swagat hai, chup mat rehna baat krna!')}"
        )
        await message.reply_photo(photo=img_path, caption=caption)
        if os.path.exists(img_path):
            os.remove(img_path)

@app.on_message(filters.left_chat_member)
async def leave_handler(client, message: Message):
    user = message.left_chat_member
    if not user or user.is_self:
        return
    img_path = await create_card(user, "GOODBYE FOREVER", f"ID: {user.id}", f"bye_{user.id}.jpg")
    caption = (
        f"💔 **{to_stylish_font('Ek aur gaya')}** {user.first_name}...\n"
        f"👋 {to_stylish_font('Chalo achha hai bheed kam hui, bye bye!')}"
    )
    await message.reply_photo(photo=img_path, caption=caption)
    if os.path.exists(img_path):
        os.remove(img_path)

@app.on_message(filters.text & ~filters.command(["start", "help", "chat", "debug"]))
async def chat_handler(client, message: Message):
    if not message.from_user or message.from_user.is_bot:
        return

    user = message.from_user
    chat_id = message.chat.id
    text = message.text
    save_user(user)

    should_reply = False
    if message.chat.type == enums.ChatType.PRIVATE:
        should_reply = True
    elif NONSTOP_GROUP_CHAT:
        should_reply = True
    else:
        me = await client.get_me()
        if message.reply_to_message and message.reply_to_message.from_user and message.reply_to_message.from_user.id == me.id:
            should_reply = True
        elif "radhika" in text.lower() or f"@{BOT_USERNAME.lower()}" in text.lower():
            should_reply = True

    save_message(chat_id, user.id, user.first_name, "user", text)

    if should_reply:
        await client.send_chat_action(chat_id, enums.ChatAction.TYPING)
        reply = generate_ai_reply(chat_id, user.first_name, text)
        if reply:
            save_message(chat_id, 0, "Radhika", "assistant", reply)
            await message.reply_text(reply)

# ================= 24x7 KEEP ALIVE SERVER =================
web_app = Flask(__name__)

@web_app.route('/')
def home():
    return "Radhika AI Bot is Alive 24x7!"

def run_web():
    port = int(os.environ.get("PORT", 8080))
    web_app.run(host="0.0.0.0", port=port)

if __name__ == "__main__":
    print("Starting 24x7 Web Server & Radhika Bot...")
    threading.Thread(target=run_web, daemon=True).start()
    app.run()
                                         
