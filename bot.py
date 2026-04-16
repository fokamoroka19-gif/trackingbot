import os
import json
import logging
from datetime import date, datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)

# ─── CONFIG ───────────────────────────────────────────────────────────────────
TOKEN = "8696043186:AAHffVqV8vnzE-twmxESaicd5tQW7S9N_vg"
DATA_FILE = "data.json"
logging.basicConfig(level=logging.INFO)

ADD_TASK, ADD_HABIT, ADD_NOTE = range(3)

# ─── KEYBOARDS ────────────────────────────────────────────────────────────────
MAIN_KB = ReplyKeyboardMarkup(
    [["➕ Задача", "➕ Привычка"], ["📝 Заметка", "🗑 Управление"], ["🔄 Обновить"]],
    resize_keyboard=True,
    is_persistent=True,
)

BACK_INLINE = InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data="back_from_conv")]])

# ─── DATA HELPERS ─────────────────────────────────────────────────────────────
def load() -> dict:
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"tasks": [], "habits": [], "notes": [], "done": {}, "chats": {}}

def save(data: dict):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def today() -> str:
    return date.today().isoformat()

def ensure_done_today(data: dict):
    d = today()
    if d not in data.get("done", {}):
        data.setdefault("done", {})[d] = {"tasks": [], "habits": []}

def get_pinned_id(data: dict, chat_id: int) -> int | None:
    return data.get("chats", {}).get(str(chat_id), {}).get("pinned_msg_id")

def set_pinned_id(data: dict, chat_id: int, msg_id: int):
    data.setdefault("chats", {}).setdefault(str(chat_id), {})["pinned_msg_id"] = msg_id

# ─── DASHBOARD ────────────────────────────────────────────────────────────────
def build_dashboard(data: dict) -> tuple[str, InlineKeyboardMarkup]:
    ensure_done_today(data)
    d = today()
    done_tasks = set(data["done"][d]["tasks"])
    done_habits = set(data["done"][d]["habits"])

    dt = datetime.now().strftime("%d.%m.%Y, %A").replace(
        "Monday", "Понедельник").replace("Tuesday", "Вторник").replace(
        "Wednesday", "Среда").replace("Thursday", "Четверг").replace(
        "Friday", "Пятница").replace("Saturday", "Суббота").replace(
        "Sunday", "Воскресенье")

    lines = [f"📅 *{dt}*\n"]
    keyboard = []

    lines += ["━━━━━━━━━━━━━━━━━━", "📋 *ЗАДАЧИ НА ДЕНЬ*", "━━━━━━━━━━━━━━━━━━"]
    if data["tasks"]:
        for i, task in enumerate(data["tasks"]):
            done = i in done_tasks
            lines.append(f"{'✅' if done else '⬜'} {task}")
            keyboard.append([InlineKeyboardButton(
                f"{'✅' if done else '⬜'} {task[:40]}", callback_data=f"toggle_task_{i}"
            )])
    else:
        lines.append("_Задач нет_")

    lines += ["", "━━━━━━━━━━━━━━━━━━", "🔥 *ПРИВЫЧКИ НА ДЕНЬ*", "━━━━━━━━━━━━━━━━━━"]
    if data["habits"]:
        for i, habit in enumerate(data["habits"]):
            done = i in done_habits
            lines.append(f"{'✅' if done else '⬜'} {habit}")
            keyboard.append([InlineKeyboardButton(
                f"{'✅' if done else '⬜'} {habit[:40]}", callback_data=f"toggle_habit_{i}"
            )])
    else:
        lines.append("_Привычек нет_")

    t_done, t_total = len(done_tasks), len(data["tasks"])
    h_done, h_total = len(done_habits), len(data["habits"])
    lines.append(f"\n📊 Задачи: {t_done}/{t_total}  |  Привычки: {h_done}/{h_total}")

    if data["notes"]:
        lines += ["", "━━━━━━━━━━━━━━━━━━", "📝 *ЗАМЕТКИ*", "━━━━━━━━━━━━━━━━━━"]
        for note in data["notes"][-3:]:
            lines.append(f"• {note['text'][:80]}{'…' if len(note['text']) > 80 else ''}")

    return "\n".join(lines), InlineKeyboardMarkup(keyboard)

def build_manage_kb(data: dict) -> InlineKeyboardMarkup | None:
    keyboard = []
    if data["tasks"]:
        keyboard.append([InlineKeyboardButton("── ЗАДАЧИ ──", callback_data="noop")])
        for i, t in enumerate(data["tasks"]):
            keyboard.append([InlineKeyboardButton(f"🗑 {t[:50]}", callback_data=f"del_task_{i}")])
    if data["habits"]:
        keyboard.append([InlineKeyboardButton("── ПРИВЫЧКИ ──", callback_data="noop")])
        for i, h in enumerate(data["habits"]):
            keyboard.append([InlineKeyboardButton(f"🗑 {h[:50]}", callback_data=f"del_habit_{i}")])
    if not keyboard:
        return None
    keyboard.append([InlineKeyboardButton("← Назад", callback_data="back_delete_msg")])
    return InlineKeyboardMarkup(keyboard)

# ─── UTILS ────────────────────────────────────────────────────────────────────
async def safe_delete(bot, chat_id: int, message_id: int):
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass

async def refresh_dashboard(ctx: ContextTypes.DEFAULT_TYPE, chat_id: int, data: dict = None):
    """Edit the pinned dashboard in place, or send + pin a new one."""
    if data is None:
        data = load()
    text, kb = build_dashboard(data)
    pinned_id = get_pinned_id(data, chat_id)
    if pinned_id:
        try:
            await ctx.bot.edit_message_text(
                chat_id=chat_id, message_id=pinned_id,
                text=text, reply_markup=kb, parse_mode="Markdown"
            )
            return
        except BadRequest as e:
            if "Message is not modified" in str(e):
                return
        except Exception:
            pass
    # Send new message and pin it
    msg = await ctx.bot.send_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="Markdown")
    try:
        await ctx.bot.pin_chat_message(chat_id=chat_id, message_id=msg.message_id, disable_notification=True)
    except Exception:
        pass
    set_pinned_id(data, chat_id, msg.message_id)
    save(data)

# ─── COMMANDS ─────────────────────────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Привет! 👋 Используй кнопки ниже.", reply_markup=MAIN_KB)
    await refresh_dashboard(ctx, update.effective_chat.id)

async def cmd_dashboard(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await refresh_dashboard(ctx, update.effective_chat.id)

async def cmd_manage(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    data = load()
    kb = build_manage_kb(data)
    if kb is None:
        await update.message.reply_text("Нечего удалять.")
        return
    await update.message.reply_text(
        "🗑 *Нажми на элемент, чтобы удалить:*", reply_markup=kb, parse_mode="Markdown"
    )

async def cmd_notes(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    data = load()
    notes = data.get("notes", [])
    if not notes:
        await update.message.reply_text("Заметок пока нет.")
        return
    lines = ["📝 *Все заметки:*\n"]
    for n in reversed(notes[-20:]):
        lines.append(f"*{n['date']}*\n{n['text']}\n")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data="back_delete_msg")]])
    await update.message.reply_text("\n".join(lines), reply_markup=kb, parse_mode="Markdown")

# ─── ADD TASK ─────────────────────────────────────────────────────────────────
async def cmd_addtask(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("✏️ Напиши задачу на день:", reply_markup=BACK_INLINE)
    ctx.user_data["prompt_msg_id"] = msg.message_id
    return ADD_TASK

async def receive_task(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    data = load()
    data.setdefault("tasks", []).append(update.message.text.strip())
    save(data)
    chat_id = update.effective_chat.id
    await safe_delete(ctx.bot, chat_id, update.message.message_id)
    if pid := ctx.user_data.pop("prompt_msg_id", None):
        await safe_delete(ctx.bot, chat_id, pid)
    await refresh_dashboard(ctx, chat_id, data)
    return ConversationHandler.END

# ─── ADD HABIT ────────────────────────────────────────────────────────────────
async def cmd_addhabit(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("✏️ Напиши привычку:", reply_markup=BACK_INLINE)
    ctx.user_data["prompt_msg_id"] = msg.message_id
    return ADD_HABIT

async def receive_habit(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    data = load()
    data.setdefault("habits", []).append(update.message.text.strip())
    save(data)
    chat_id = update.effective_chat.id
    await safe_delete(ctx.bot, chat_id, update.message.message_id)
    if pid := ctx.user_data.pop("prompt_msg_id", None):
        await safe_delete(ctx.bot, chat_id, pid)
    await refresh_dashboard(ctx, chat_id, data)
    return ConversationHandler.END

# ─── ADD NOTE ─────────────────────────────────────────────────────────────────
async def cmd_addnote(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("📝 Напиши заметку:", reply_markup=BACK_INLINE)
    ctx.user_data["prompt_msg_id"] = msg.message_id
    return ADD_NOTE

async def receive_note(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    data = load()
    data.setdefault("notes", []).append({"text": update.message.text.strip(), "date": today()})
    save(data)
    chat_id = update.effective_chat.id
    await safe_delete(ctx.bot, chat_id, update.message.message_id)
    if pid := ctx.user_data.pop("prompt_msg_id", None):
        await safe_delete(ctx.bot, chat_id, pid)
    await refresh_dashboard(ctx, chat_id, data)
    return ConversationHandler.END

async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if pid := ctx.user_data.pop("prompt_msg_id", None):
        await safe_delete(ctx.bot, chat_id, pid)
    return ConversationHandler.END

# ─── BACK HANDLERS ────────────────────────────────────────────────────────────
async def back_from_conv(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Back button inside a conversation — deletes the prompt message."""
    q = update.callback_query
    await q.answer()
    await safe_delete(ctx.bot, q.message.chat_id, q.message.message_id)
    ctx.user_data.pop("prompt_msg_id", None)
    return ConversationHandler.END

async def back_delete_msg(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Back button on manage/notes panels — just deletes the panel message."""
    q = update.callback_query
    await q.answer()
    await safe_delete(ctx.bot, q.message.chat_id, q.message.message_id)

# ─── CALLBACKS ────────────────────────────────────────────────────────────────
async def handle_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = load()
    ensure_done_today(data)
    d = today()
    cb = q.data

    if cb.startswith("toggle_task_"):
        i = int(cb.split("_")[2])
        done = data["done"][d]["tasks"]
        if i in done:
            done.remove(i)
        else:
            done.append(i)
        save(data)
        text, kb = build_dashboard(data)
        try:
            await q.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
        except BadRequest as e:
            if "Message is not modified" not in str(e):
                raise

    elif cb.startswith("toggle_habit_"):
        i = int(cb.split("_")[2])
        done = data["done"][d]["habits"]
        if i in done:
            done.remove(i)
        else:
            done.append(i)
        save(data)
        text, kb = build_dashboard(data)
        try:
            await q.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
        except BadRequest as e:
            if "Message is not modified" not in str(e):
                raise

    elif cb.startswith("del_task_"):
        i = int(cb.split("_")[2])
        if 0 <= i < len(data["tasks"]):
            data["tasks"].pop(i)
            data["done"][d]["tasks"] = []
            save(data)
        kb = build_manage_kb(data)
        if kb:
            await q.edit_message_text("🗑 *Нажми на элемент, чтобы удалить:*", reply_markup=kb, parse_mode="Markdown")
        else:
            await q.edit_message_text("✅ Список пуст.")

    elif cb.startswith("del_habit_"):
        i = int(cb.split("_")[2])
        if 0 <= i < len(data["habits"]):
            data["habits"].pop(i)
            data["done"][d]["habits"] = []
            save(data)
        kb = build_manage_kb(data)
        if kb:
            await q.edit_message_text("🗑 *Нажми на элемент, чтобы удалить:*", reply_markup=kb, parse_mode="Markdown")
        else:
            await q.edit_message_text("✅ Список пуст.")

    elif cb == "noop":
        pass

# ─── ERROR HANDLER ────────────────────────────────────────────────────────────
async def error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    logging.error(f"Ошибка: {ctx.error}")

# ─── MAIN ─────────────────────────────────────────────────────────────────────
def main():
    app = (
        Application.builder()
        .token(TOKEN)
        .connect_timeout(30.0)
        .read_timeout(30.0)
        .write_timeout(30.0)
        .get_updates_connect_timeout(30.0)
        .get_updates_read_timeout(30.0)
        .build()
    )

    back_cb = CallbackQueryHandler(back_from_conv, pattern="^back_from_conv$")

    conv_task = ConversationHandler(
        entry_points=[
            CommandHandler("addtask", cmd_addtask),
            MessageHandler(filters.Regex("^➕ Задача$"), cmd_addtask),
        ],
        states={ADD_TASK: [
            MessageHandler(filters.TEXT & ~filters.COMMAND, receive_task),
            back_cb,
        ]},
        fallbacks=[CommandHandler("cancel", cancel)],
    )
    conv_habit = ConversationHandler(
        entry_points=[
            CommandHandler("addhabit", cmd_addhabit),
            MessageHandler(filters.Regex("^➕ Привычка$"), cmd_addhabit),
        ],
        states={ADD_HABIT: [
            MessageHandler(filters.TEXT & ~filters.COMMAND, receive_habit),
            back_cb,
        ]},
        fallbacks=[CommandHandler("cancel", cancel)],
    )
    conv_note = ConversationHandler(
        entry_points=[
            CommandHandler("addnote", cmd_addnote),
            MessageHandler(filters.Regex("^📝 Заметка$"), cmd_addnote),
        ],
        states={ADD_NOTE: [
            MessageHandler(filters.TEXT & ~filters.COMMAND, receive_note),
            back_cb,
        ]},
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_error_handler(error_handler)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("dashboard", cmd_dashboard))
    app.add_handler(CommandHandler("notes", cmd_notes))
    app.add_handler(conv_task)
    app.add_handler(conv_habit)
    app.add_handler(conv_note)
    app.add_handler(CallbackQueryHandler(back_delete_msg, pattern="^back_delete_msg$"))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.Regex("^🗑 Управление$"), cmd_manage))
    app.add_handler(MessageHandler(filters.Regex("^🔄 Обновить$"), cmd_dashboard))

    print("Бот запущен! Нажми Ctrl+C для остановки.")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
