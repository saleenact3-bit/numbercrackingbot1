import os
import random
import sqlite3
import time

from telegram import Update
from telegram.constants import ChatType
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
DB_PATH = os.getenv("DB_PATH", "levelbot.db")
XP_MIN = 15
XP_MAX = 25
COOLDOWN_SECONDS = 60


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                first_name TEXT NOT NULL DEFAULT '',
                username TEXT NOT NULL DEFAULT '',
                xp INTEGER NOT NULL DEFAULT 0,
                level INTEGER NOT NULL DEFAULT 0,
                last_xp INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (chat_id, user_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chats (
                chat_id INTEGER PRIMARY KEY,
                title TEXT NOT NULL DEFAULT ''
            )
        """)


def xp_for_level(level: int) -> int:
    return 5 * level * level + 50 * level


def level_from_xp(xp: int) -> int:
    level = 0
    while xp >= xp_for_level(level + 1):
        level += 1
    return level


def ensure_user(conn, chat_id: int, user) -> sqlite3.Row:
    conn.execute(
        """
        INSERT INTO users (chat_id, user_id, first_name, username)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(chat_id, user_id) DO UPDATE SET
            first_name = excluded.first_name,
            username = excluded.username
        """,
        (chat_id, user.id, user.first_name or "", user.username or ""),
    )
    return conn.execute(
        "SELECT * FROM users WHERE chat_id = ? AND user_id = ?",
        (chat_id, user.id),
    ).fetchone()


def display_name(row: sqlite3.Row) -> str:
    if row["username"]:
        return f"@{row['username']}"
    return row["first_name"] or f"User {row['user_id']}"


def progress_bar(current: int, needed: int, size: int = 12) -> str:
    if needed <= 0:
        return "█" * size
    filled = min(size, int(size * current / needed))
    return "█" * filled + "░" * (size - filled)


async def is_admin(update: Update) -> bool:
    if update.effective_chat.type == ChatType.PRIVATE:
        return True
    member = await update.effective_chat.get_member(update.effective_user.id)
    return member.status in ("administrator", "creator")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "👋 സ്വാഗതം!\n\n"
        "ഞാൻ ഒരു Telegram leveling bot ആണ്.\n"
        "ഗ്രൂപ്പിൽ സന്ദേശങ്ങൾ അയച്ചാൽ XP ലഭിക്കും, ലെവൽ ഉയരും.\n\n"
        "Commands:\n"
        "/rank - നിങ്ങളുടെ ലെവലും റാങ്കും\n"
        "/top - ഗ്രൂപ്പിലെ ടോപ്പ് 10\n"
        "/help - സഹായം"
    )
    await update.message.reply_text(text)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "📖 Level Bot Help\n\n"
        "/rank – നിങ്ങളുടെ XP, level, rank\n"
        "/top – ടോപ്പ് 10 യൂസർമാർ\n"
        "/setxp <xp> – ഒരു യൂസറുടെ XP സെറ്റ് ചെയ്യുക (admin, reply)\n"
        "/reset – ഗ്രൂപ്പിലെ എല്ലാ XP-യും റീസെറ്റ് ചെയ്യുക (admin)\n\n"
        f"ഓരോ സന്ദേശത്തിനും {XP_MIN}–{XP_MAX} XP ലഭിക്കും.\n"
        f"ഒരു യൂസർക്ക് {COOLDOWN_SECONDS} സെക്കൻഡിൽ ഒരിക്കൽ മാത്രം XP ലഭിക്കും."
    )
    await update.message.reply_text(text)


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not message or not chat or not user or user.is_bot:
        return
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return

    now = int(time.time())

    with db() as conn:
        conn.execute(
            "INSERT INTO chats (chat_id, title) VALUES (?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET title = excluded.title",
            (chat.id, chat.title or ""),
        )
        row = ensure_user(conn, chat.id, user)

        if now - row["last_xp"] < COOLDOWN_SECONDS:
            return

        gained = random.randint(XP_MIN, XP_MAX)
        new_xp = row["xp"] + gained
        old_level = row["level"]
        new_level = level_from_xp(new_xp)

        conn.execute(
            "UPDATE users SET xp = ?, level = ?, last_xp = ? "
            "WHERE chat_id = ? AND user_id = ?",
            (new_xp, new_level, now, chat.id, user.id),
        )

    if new_level > old_level:
        await message.reply_text(
            f"🎉 അഭിനന്ദനങ്ങൾ {user.mention_html()}!\n"
            f"നിങ്ങൾ ലെവൽ {new_level} ആയി ഉയർന്നു!",
            parse_mode="HTML",
        )


async def rank(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    user = update.effective_user

    if chat.type == ChatType.PRIVATE:
        await update.message.reply_text("ഈ കമാൻഡ് ഒരു ഗ്രൂപ്പിൽ ഉപയോഗിക്കുക.")
        return

    with db() as conn:
        row = ensure_user(conn, chat.id, user)
        rank_number = conn.execute(
            "SELECT COUNT(*) + 1 FROM users WHERE chat_id = ? AND xp > ?",
            (chat.id, row["xp"]),
        ).fetchone()[0]

    current_level_xp = xp_for_level(row["level"])
    next_level_xp = xp_for_level(row["level"] + 1)
    in_level = max(0, row["xp"] - current_level_xp)
    needed = max(1, next_level_xp - current_level_xp)

    text = (
        f"📊 <b>{display_name(row)}</b>\n"
        f"🏅 Level: <b>{row['level']}</b>\n"
        f"⭐ XP: <b>{row['xp']}</b>\n"
        f"📈 Rank: <b>#{rank_number}</b>\n"
        f"{progress_bar(in_level, needed)} {in_level}/{needed}\n"
        f"അടുത്ത ലെവലിന് {needed - in_level} XP കൂടി വേണം."
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def top(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat

    if chat.type == ChatType.PRIVATE:
        await update.message.reply_text("ഈ കമാൻഡ് ഒരു ഗ്രൂപ്പിൽ ഉപയോഗിക്കുക.")
        return

    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM users WHERE chat_id = ? AND xp > 0 "
            "ORDER BY xp DESC LIMIT 10",
            (chat.id,),
        ).fetchall()

    if not rows:
        await update.message.reply_text("ഇതുവരെ ആർക്കും XP ലഭിച്ചിട്ടില്ല.")
        return

    lines = ["🏆 <b>Top 10</b>\n"]
    medals = ["🥇", "🥈", "🥉"]
    for index, row in enumerate(rows, start=1):
        prefix = medals[index - 1] if index <= 3 else f"{index}."
        lines.append(
            f"{prefix} {display_name(row)} — Level {row['level']} ({row['xp']} XP)"
        )

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def setxp(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await is_admin(update):
        await update.message.reply_text("ഈ കമാൻഡ് അഡ്മിനുകൾക്ക് മാത്രമാണ്.")
        return

    if not update.message.reply_to_message:
        await update.message.reply_text("ഒരു യൂസറുടെ മെസേജിന് reply ചെയ്ത് /setxp <number> ഉപയോഗിക്കുക.")
        return

    if not context.args:
        await update.message.reply_text("ഉദാഹരണം: /setxp 500")
        return

    try:
        amount = max(0, int(context.args[0]))
    except ValueError:
        await update.message.reply_text("XP ഒരു പോസിറ്റീവ് സംഖ്യ ആയിരിക്കണം.")
        return

    target = update.message.reply_to_message.from_user
    level = level_from_xp(amount)

    with db() as conn:
        ensure_user(conn, update.effective_chat.id, target)
        conn.execute(
            "UPDATE users SET xp = ?, level = ? WHERE chat_id = ? AND user_id = ?",
            (amount, level, update.effective_chat.id, target.id),
        )

    await update.message.reply_text(
        f"✅ {target.first_name} എന്നയാളുടെ XP {amount} ആയി സെറ്റ് ചെയ്തു (Level {level})."
    )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await is_admin(update):
        await update.message.reply_text("ഈ കമാൻഡ് അഡ്മിനുകൾക്ക് മാത്രമാണ്.")
        return

    with db() as conn:
        conn.execute(
            "UPDATE users SET xp = 0, level = 0, last_xp = 0 WHERE chat_id = ?",
            (update.effective_chat.id,),
        )

    await update.message.reply_text("🧹 ഈ ഗ്രൂപ്പിലെ എല്ലാ XP-യും റീസെറ്റ് ചെയ്തു.")


def main() -> None:
    if TOKEN == "YOUR_BOT_TOKEN_HERE":
        raise SystemExit("BOT_TOKEN environment variable സെറ്റ് ചെയ്യുക.")

    init_db()
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("rank", rank))
    app.add_handler(CommandHandler("top", top))
    app.add_handler(CommandHandler("setxp", setxp))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))

    print("Level bot running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
