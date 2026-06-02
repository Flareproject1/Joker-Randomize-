import asyncio
import sqlite3
import random
from datetime import datetime

from aiogram import Bot, Dispatcher, types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

import os

TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = -1003973597476

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# ---------- FSM ----------
class GiveawayStates(StatesGroup):
    title = State()
    prize = State()
    winners = State()
    start_time = State()
    end_time = State()


# ---------- DB ----------
def init_db():
    conn = sqlite3.connect("giveaway.db")
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS giveaways (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        prize TEXT,
        winners INTEGER,
        start_time TEXT,
        end_time TEXT,
        message_id INTEGER
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER,
        giveaway_id INTEGER,
        UNIQUE(user_id, giveaway_id)
    )
    """)

    conn.commit()
    conn.close()


# ---------- CREATE ----------
@dp.message(Command("create"))
async def create(message: types.Message, state: FSMContext):
    await state.set_state(GiveawayStates.title)
    await message.answer("Название розыгрыша:")


@dp.message(GiveawayStates.title)
async def title(message: types.Message, state: FSMContext):
    await state.update_data(title=message.text)
    await state.set_state(GiveawayStates.prize)
    await message.answer("Приз:")


@dp.message(GiveawayStates.prize)
async def prize(message: types.Message, state: FSMContext):
    await state.update_data(prize=message.text)
    await state.set_state(GiveawayStates.winners)
    await message.answer("Кол-во победителей:")


@dp.message(GiveawayStates.winners)
async def winners(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        return await message.answer("Введите число")

    await state.update_data(winners=int(message.text))
    await state.set_state(GiveawayStates.start_time)
    await message.answer("Дата старта: 2026-06-01 18:00")


@dp.message(GiveawayStates.start_time)
async def start(message: types.Message, state: FSMContext):
    try:
        datetime.strptime(message.text, "%Y-%m-%d %H:%M")
    except:
        return await message.answer("Неверный формат")

    await state.update_data(start_time=message.text)
    await state.set_state(GiveawayStates.end_time)
    await message.answer("Дата конца:")


@dp.message(GiveawayStates.end_time)
async def end(message: types.Message, state: FSMContext):
    try:
        datetime.strptime(message.text, "%Y-%m-%d %H:%M")
    except:
        return await message.answer("Неверный формат")

    data = await state.get_data()
    data["end_time"] = message.text

    conn = sqlite3.connect("giveaway.db")
    cursor = conn.cursor()

    cursor.execute("""
    INSERT INTO giveaways (title, prize, winners, start_time, end_time)
    VALUES (?, ?, ?, ?, ?)
    """, (data["title"], data["prize"], data["winners"], data["start_time"], data["end_time"]))

    giveaway_id = cursor.lastrowid
    conn.commit()
    conn.close()

    await message.answer("✅ Создано")

    asyncio.create_task(publish_giveaway(giveaway_id))
    await state.clear()


# ---------- PUBLISH ----------
async def publish_giveaway(giveaway_id):
    conn = sqlite3.connect("giveaway.db")
    cursor = conn.cursor()

    cursor.execute("SELECT title, prize, winners, start_time FROM giveaways WHERE id=?", (giveaway_id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return

    title, prize, winners_count, start_time = row
    start_dt = datetime.strptime(start_time, "%Y-%m-%d %H:%M")

    wait = (start_dt - datetime.now()).total_seconds()
    if wait > 0:
        await asyncio.sleep(wait)

    text = f"🎉 <b>{title}</b>\n\n🎁 {prize}\n👥 Победителей: {winners_count}\n\n"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎉 Участвовать (0)", callback_data=f"join_{giveaway_id}")]
    ])

    msg = await bot.send_message(
        CHANNEL_ID,
        text,
        parse_mode="HTML",
        reply_markup=kb
    )

    conn = sqlite3.connect("giveaway.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE giveaways SET message_id=? WHERE id=?", (msg.message_id, giveaway_id))
    conn.commit()
    conn.close()

    asyncio.create_task(end_giveaway(giveaway_id))


# ---------- JOIN ----------
@dp.callback_query(F.data.startswith("join_"))
async def join(callback: types.CallbackQuery):
    giveaway_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id

    conn = sqlite3.connect("giveaway.db")
    cursor = conn.cursor()

    cursor.execute(
        "SELECT end_time FROM giveaways WHERE id=?",
        (giveaway_id,)
    )
    row = cursor.fetchone()

    if not row:
        conn.close()
        return await callback.answer("Розыгрыш не найден", show_alert=True)

    end_dt = datetime.strptime(row[0], "%Y-%m-%d %H:%M")

    if datetime.now() >= end_dt:
        conn.close()
        return await callback.answer(
            "❌ Розыгрыш завершён",
            show_alert=True
        )

    cursor.execute(
        "SELECT 1 FROM users WHERE user_id=? AND giveaway_id=?",
        (user_id, giveaway_id)
    )

    if cursor.fetchone():
        conn.close()
        return await callback.answer(
            "❗ Ты уже участвуешь",
            show_alert=True
        )

    cursor.execute(
        "INSERT INTO users (user_id, giveaway_id) VALUES (?, ?)",
        (user_id, giveaway_id)
    )
    conn.commit()

    cursor.execute(
        "SELECT COUNT(*) FROM users WHERE giveaway_id=?",
        (giveaway_id,)
    )
    count = cursor.fetchone()[0]

    cursor.execute(
        """
        SELECT message_id, title, prize, winners
        FROM giveaways
        WHERE id=?
        """,
        (giveaway_id,)
    )

    message_id, title, prize, winners_count = cursor.fetchone()
    conn.close()

    text = (
        f"🎉 <b>{title}</b>\n\n"
        f"🎁 {prize}\n"
        f"👥 Победителей: {winners_count}\n\n"
        f"🔥 Участников: {count}"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"🎉 Участвовать ({count})",
                    callback_data=f"join_{giveaway_id}"
                )
            ]
        ]
    )

    try:
        await bot.edit_message_text(
            chat_id=CHANNEL_ID,
            message_id=message_id,
            text=text,
            parse_mode="HTML",
            reply_markup=kb
        )
    except Exception as e:
        print("EDIT ERROR:", e)

    await callback.answer(
        f"✅ Участвуешь! ({count})",
        show_alert=True
    )


# ---------- END ----------
async def end_giveaway(giveaway_id):
    conn = sqlite3.connect("giveaway.db")
    cursor = conn.cursor()

    cursor.execute("SELECT end_time, winners, title FROM giveaways WHERE id=?", (giveaway_id,))
    row = cursor.fetchone()

    if not row:
        conn.close()
        return

    end_time, winners_count, title = row
    end_dt = datetime.strptime(end_time, "%Y-%m-%d %H:%M")

    wait = (end_dt - datetime.now()).total_seconds()
    if wait > 0:
        await asyncio.sleep(wait)

    cursor.execute("SELECT user_id FROM users WHERE giveaway_id=?", (giveaway_id,))
    users = [u[0] for u in cursor.fetchall()]
    conn.close()

    if not users:
        await bot.send_message(CHANNEL_ID, f"❌ {title} — нет участников")
        return

    winners = random.sample(users, min(len(users), winners_count))

    text = "🏆 Победители:\n\n"
    for w in winners:
        text += f"<a href='tg://user?id={w}'>Участник</a>\n"

    await bot.send_message(CHANNEL_ID, text, parse_mode="HTML")


# ---------- MAIN ----------
async def main():
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())