import os
import logging
import threading
import time
import aiosqlite
import asyncio
from http.server import SimpleHTTPRequestHandler, HTTPServer
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

BOT_TOKEN = "8286933669:AAEXkwFigWb2Hu8t29Qt-McJPB-RFCajMOo"
OWNER_ID = 8571730624
DB_NAME = "bot_database.db"

async def init_db():
    """Database initialize karo"""
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute('CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT)')
        await db.execute('CREATE TABLE IF NOT EXISTS warnings (user_id INTEGER, chat_id INTEGER, warn_count INTEGER DEFAULT 0, PRIMARY KEY (user_id, chat_id))')
        await db.execute('CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT, reporter_id INTEGER, reported_id INTEGER, reason TEXT, message_id INTEGER, chat_id INTEGER)')
        await db.commit()
    print("✅ Database initialized successfully!")

async def add_user(user):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute('INSERT OR REPLACE INTO users VALUES (?, ?, ?)', (user.id, user.username, user.first_name))
        await db.commit()

async def get_warns(user_id, chat_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute('SELECT warn_count FROM warnings WHERE user_id = ? AND chat_id = ?', (user_id, chat_id)) as cursor:
            res = await cursor.fetchone()
            return res[0] if res else 0

async def add_warn(user_id, chat_id):
    async with aiosqlite.connect(DB_NAME) as db:
        current = await get_warns(user_id, chat_id)
        new = current + 1
        await db.execute('INSERT OR REPLACE INTO warnings VALUES (?, ?, ?)', (user_id, chat_id, new))
        await db.commit()
        return new

async def reset_warns(user_id, chat_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute('DELETE FROM warnings WHERE user_id = ? AND chat_id = ?', (user_id, chat_id))
        await db.commit()

user_message_cache = {}

async def check_spam(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    current_time = time.time()
    cache = user_message_cache.get(user_id, [])
    cache = [t for t in cache if current_time - t < 5]
    cache.append(current_time)
    user_message_cache[user_id] = cache
    if len(cache) >= 5:
        until = int(time.time() + 3600)
        await context.bot.restrict_chat_member(update.effective_chat.id, user_id, ChatPermissions(can_send_messages=False), until_date=until)
        await update.message.reply_text("Spam detected! Muted for 1 hour.")
        return True
    return False

async def check_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.effective_message.text or update.effective_message.caption or "").lower()
    if any(p in text for p in ["http://", "https://", "t.me/", "www.", ".com"]):
        try:
            await context.bot.delete_message(update.effective_chat.id, update.effective_message.message_id)
        except:
            pass
        return True
    return False

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        await add_user(update.effective_user)
        await update.message.reply_text("Advanced Group Management Bot Started Successfully 🚀")
    except Exception as e:
        logger.error(f"Start command error: {e}")
        await update.message.reply_text(f"Error: {str(e)}")

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "<b>Commands:</b>\n"
        "/start - Start bot\n"
        "/help - Show help\n"
        "/report - Report (reply to message)\n"
        "/ban - Ban (reply required)\n"
        "/mute [min] - Mute (reply required)\n"
        "/unmute - Unmute (reply required)\n"
        "/warnings - Check warns\n"
        "/clearwarnings - Clear warns"
    )
    await update.message.reply_text(help_text, parse_mode='HTML')

async def report_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.reply_to_message:
        await update.message.reply_text("Reply to a message to report it.")
        return
    reported = update.message.reply_to_message.from_user
    chat = update.effective_chat
    keyboard = [[
        InlineKeyboardButton("Warn", callback_data=f"warn_{reported.id}_{chat.id}"),
        InlineKeyboardButton("Mute 1h", callback_data=f"mute_{reported.id}_{chat.id}_60"),
        InlineKeyboardButton("Ban", callback_data=f"ban_{reported.id}_{chat.id}"),
        InlineKeyboardButton("Ignore", callback_data="ignore")
    ]]
    await context.bot.send_message(OWNER_ID, f"🚨 <b>New Report</b>\nChat: {chat.title}\nUser: {reported.mention_html()}", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode='HTML')
    await update.message.reply_text("Report sent to admin.")

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "ignore":
        await query.edit_message_text("Report ignored.")
        return
    parts = query.data.split('_')
    if len(parts) < 3:
        await query.edit_message_text("Invalid callback data.")
        return
    action, user_id, chat_id = parts[0], parts[1], parts[2]
    try:
        user_id, chat_id = int(user_id), int(chat_id)
    except:
        await query.edit_message_text("Invalid data format.")
        return
    try:
        if action == "warn":
            new = await add_warn(user_id, chat_id)
            await context.bot.send_message(chat_id, f"Admin action: User warned ({new}/5)")
            await query.edit_message_text(f"User warned ({new})")
        elif action == "mute":
            await context.bot.restrict_chat_member(chat_id, user_id, ChatPermissions(can_send_messages=False), until_date=int(time.time()+3600))
            await context.bot.send_message(chat_id, "Admin action: User muted for 1 hour.")
            await query.edit_message_text("User muted.")
        elif action == "ban":
            await context.bot.ban_chat_member(chat_id, user_id)
            await context.bot.send_message(chat_id, "Admin action: User banned.")
            await query.edit_message_text("User banned.")
    except Exception as e:
        logger.error(f"Callback error: {e}")
        await query.edit_message_text(f"Error: {str(e)[:100]}")

async def admin_ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message:
        user = update.message.reply_to_message.from_user
        try:
            await context.bot.ban_chat_member(update.effective_chat.id, user.id)
            await update.message.reply_text(f"Banned {user.mention_html()}", parse_mode='HTML')
        except Exception as e:
            await update.message.reply_text(f"Error: {str(e)}")

async def admin_mute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message:
        user = update.message.reply_to_message.from_user
        dur = int(context.args[0]) * 60 if context.args else 3600
        try:
            await context.bot.restrict_chat_member(update.effective_chat.id, user.id, ChatPermissions(can_send_messages=False), until_date=int(time.time()+dur))
            await update.message.reply_text(f"Muted {user.mention_html()} for {dur//60}m", parse_mode='HTML')
        except Exception as e:
            await update.message.reply_text(f"Error: {str(e)}")

async def admin_unmute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message:
        user = update.message.reply_to_message.from_user
        try:
            await context.bot.restrict_chat_member(update.effective_chat.id, user.id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
            await update.message.reply_text(f"Unmuted {user.mention_html()}", parse_mode='HTML')
        except Exception as e:
            await update.message.reply_text(f"Error: {str(e)}")

async def admin_warns(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.message.reply_to_message.from_user if update.message.reply_to_message else update.effective_user
    count = await get_warns(user.id, update.effective_chat.id)
    await update.message.reply_text(f"{user.mention_html()} has {count} warnings.", parse_mode='HTML')

async def admin_clear(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message:
        user = update.message.reply_to_message.from_user
        await reset_warns(user.id, update.effective_chat.id)
        await update.message.reply_text(f"Cleared warnings for {user.mention_html()}", parse_mode='HTML')

async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or update.effective_user.is_bot:
        return
    try:
        await add_user(update.effective_user)
    except:
        pass
    if await check_spam(update, context) or await check_link(update, context):
        return

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Error handler - important!"""
    logger.error(f"Exception while handling an update: {context.error}")
    if update and update.effective_message:
        await update.effective_message.reply_text("An error occurred. Please try again.")

def run_http_server():
    try:
        server = HTTPServer(('0.0.0.0', 5000), SimpleHTTPRequestHandler)
        logger.info("HTTP Server started on port 5000")
        server.serve_forever()
    except Exception as e:
        logger.error(f"HTTP Server error: {e}")

async def main():
    # Database ko pehle initialize karo (IMPORTANT!)
    print("🔧 Initializing database...")
    await init_db()
    
    # HTTP server ko background thread mein run karo
    http_thread = threading.Thread(target=run_http_server, daemon=True)
    http_thread.start()
    
    if not BOT_TOKEN:
        print("❌ Error: BOT_TOKEN not set!")
        return
    
    print("🤖 Bot initializing...")
    
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    
    # Error handler add karo
    app.add_error_handler(error_handler)
    
    # Handlers register karein
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("report", report_user))
    app.add_handler(CommandHandler("ban", admin_ban))
    app.add_handler(CommandHandler("mute", admin_mute))
    app.add_handler(CommandHandler("unmute", admin_unmute))
    app.add_handler(CommandHandler("warnings", admin_warns))
    app.add_handler(CommandHandler("clearwarnings", admin_clear))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    
    print("🔄 Starting polling...")
    
    async with app:
        await app.start()
        await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
        print("✅ Bot is running! Send messages to test...")
        try:
            while True:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            print("\n⏹️  Bot stopped by user")
        finally:
            await app.updater.stop()
            await app.stop()

if __name__ == "__main__":
    asyncio.run(main())