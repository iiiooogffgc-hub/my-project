import asyncio
import json
import os
import urllib.request
from telegram import (
    Update,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from db import (
    init_db,
    get_user_stats,
    get_admin_stats,
    get_rate,
    set_rate,
)

TOKEN = "8329060710:AAEl9GkUuRrHT3Tj5idYLKznbeE9X8jVx5E"
ADMIN_ID = 7807887557
QUEUE_FILE = "/root/ton_bot/queue.json"

MIN_RUB = 150
MAX_RUB = 13000

RST_LABEL = "№1 Покупка РСТ TON"
NST_LABEL = "№2 Покупка НСТ TON"
RST_WALLET = "UQCt0pY4sGrZGjq3yyD-HnfURA1bM7ahscM0Ha3LD0hqcPjU"
NST_WALLET = "UQBjE-CcTbFRf_W7Tj180X6aA99fRMbrMWn0ieP4rRegPcGg"

BTN_BUY = "💎 Купить TON"
BTN_PROFILE = "👤 Профиль"
BTN_HELP = "ℹ️ Помощь"


# ------------------ КУРС TON ------------------

def fetch_ton_rate():
    try:
        url = "https://api.coingecko.com/api/v3/simple/price?ids=the-open-network&vs_currencies=rub"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read())
            rate = float(data["the-open-network"]["rub"])
            set_rate(rate)
            print(f"💱 Курс обновлён: {rate} ₽/TON")
            return rate
    except Exception as e:
        print(f"⚠️ Не удалось получить курс: {e}")
        cached = get_rate()
        return cached["rate_rub_per_ton"] if cached else 135.0


async def update_rate_loop():
    while True:
        try:
            fetch_ton_rate()
        except Exception as e:
            print(f"⚠️ update_rate_loop: {e}")
        await asyncio.sleep(3 * 60 * 60)


def get_current_rate():
    cached = get_rate()
    if cached and cached.get("rate_rub_per_ton"):
        return cached["rate_rub_per_ton"]
    return fetch_ton_rate()


# ------------------ КЛАВИАТУРЫ ------------------

def build_reply_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(BTN_BUY)],
            [KeyboardButton(BTN_PROFILE), KeyboardButton(BTN_HELP)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def build_buy_inline():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(RST_LABEL, callback_data="buy_rst")],
        [InlineKeyboardButton(NST_LABEL, callback_data="buy_nst")],
    ])


# ------------------ ОЧЕРЕДЬ ------------------

def load_queue():
    if not os.path.exists(QUEUE_FILE):
        return []
    try:
        with open(QUEUE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_queue(queue):
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue, f, ensure_ascii=False, indent=2)


def add_to_queue(user_id, rub_amount, wallet, deal_type):
    queue = load_queue()
    queue = [x for x in queue if x.get("user_id") != user_id]
    queue.append({
        "user_id": user_id,
        "rub": float(rub_amount),
        "wallet": wallet,
        "deal_type": deal_type,
        "status": "pending",
    })
    save_queue(queue)


def get_user_result(user_id):
    queue = load_queue()
    for item in queue:
        if item.get("user_id") == user_id:
            return item.get("status"), item
    return None, None


def mark_sent(user_id):
    queue = load_queue()
    for item in queue:
        if item.get("user_id") == user_id and item.get("status") == "done":
            item["status"] = "sent"
            break
    save_queue(queue)


# ------------------ ФОРМАТИРОВАНИЕ ------------------

def format_stats_text(stats, rate, title):
    rate = rate or 135.0
    lines = [title, ""]
    periods = [("all_time", "📅 За всё время"), ("month", "🗓 Этот месяц")]
    for period_key, period_name in periods:
        rows = stats.get(period_key, [])
        lines.append(period_name)
        if not rows:
            lines.append("   Покупок пока нет")
        else:
            for r in rows:
                ton = r["ton_sum"] or 0.0
                rub_calc = ton * rate
                lines.append(f"   • {r['deal_type']}")
                lines.append(f"     💎 {ton:.4f} TON  (~{rub_calc:,.0f} ₽)  —  {r['cnt']} покупок")
        lines.append("")
    lines.append(f"💱 Текущий курс: {rate:,.2f} ₽ / TON")
    return "\n".join(lines)


def welcome_text():
    return (
        "💎 Покупка TON\n\n"
        "Выберите действие на клавиатуре ниже.\n\n"
        "📌 Лимит одной заявки: от 150 ₽ до 13 000 ₽\n"
        "📌 После выбора варианта отправьте сумму в рублях.\n\n"
        "Ссылка на оплату будет отправлена автоматически."
    )


def help_text():
    return (
        "ℹ️ Помощь\n\n"
        "1. Нажмите «💎 Купить TON» на клавиатуре внизу.\n"
        "2. Выберите вариант покупки (№1 РСТ или №2 НСТ).\n"
        "3. Отправьте сумму в рублях (от 150 до 13 000).\n"
        "4. Получите ссылку на оплату.\n"
        "5. После оплаты TON поступят на кошелёк автоматически.\n\n"
        "👤 «Профиль» — ваша история покупок и статистика.\n"
        "📊 /status — статус текущей заявки."
    )


# ------------------ ХЕНДЛЕРЫ ------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    init_db()
    context.user_data["selected_wallet"] = None
    context.user_data["selected_type"] = None
    await update.message.reply_text(
        welcome_text(),
        reply_markup=build_reply_keyboard(),
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    status, item = get_user_result(user_id)
    if not status:
        await update.message.reply_text("ℹ️ У вас пока нет активной заявки.")
        return
    if status in ("pending", "processing"):
        await update.message.reply_text("⏳ Заявка ещё обрабатывается. Ссылка будет отправлена автоматически.")
        return
    if status == "done" and item and item.get("link"):
        await update.message.reply_text(
            f"✅ Ссылка для оплаты готова:\n{item['link']}\n\nПосле оплаты TON поступят на указанный кошелёк."
        )
        mark_sent(user_id)
        return
    if status == "sent" and item and item.get("link"):
        await update.message.reply_text(f"🔗 Ссылка уже была сформирована:\n{item['link']}")
        return
    if status == "error":
        await update.message.reply_text(
            f"❌ Не удалось создать платёж.\nПричина: {item.get('error', 'неизвестно')}"
        )
        return
    await update.message.reply_text("⚠️ Не удалось определить статус заявки.")


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Нет доступа.")
        return
    rate = get_current_rate()
    stats = get_admin_stats()
    text = format_stats_text(stats, rate, "📊 Общая статистика (Админ)")
    await update.message.reply_text(text)


async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    rate = get_current_rate()
    stats = get_user_stats(user_id)
    text = format_stats_text(stats, rate, "👤 Ваш профиль")
    await update.message.reply_text(text)


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "buy_rst":
        context.user_data["selected_wallet"] = RST_WALLET
        context.user_data["selected_type"] = RST_LABEL
        await query.edit_message_text(
            "✅ Выбран режим: №1 Покупка РСТ TON\n\nТеперь отправьте сумму в рублях."
        )
        return

    if query.data == "buy_nst":
        context.user_data["selected_wallet"] = NST_WALLET
        context.user_data["selected_type"] = NST_LABEL
        await query.edit_message_text(
            "✅ Выбран режим: №2 Покупка НСТ TON\n\nТеперь отправьте сумму в рублях."
        )
        return


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = (update.message.text or "").strip()

    # Кнопки нижней клавиатуры
    if text == BTN_BUY:
        context.user_data["selected_wallet"] = None
        context.user_data["selected_type"] = None
        await update.message.reply_text(
            "Выберите вариант покупки:",
            reply_markup=build_buy_inline(),
        )
        return

    if text == BTN_PROFILE:
        await show_profile(update, context)
        return

    if text == BTN_HELP:
        await update.message.reply_text(help_text())
        return

    # Ввод суммы
    selected_wallet = context.user_data.get("selected_wallet")
    selected_type = context.user_data.get("selected_type")

    if not selected_wallet or not selected_type:
        await update.message.reply_text(
            "⚠️ Сначала нажмите «💎 Купить TON» и выберите вариант покупки.",
            reply_markup=build_reply_keyboard(),
        )
        return

    text_num = text.replace(",", ".")
    try:
        rub_amount = float(text_num)
    except ValueError:
        await update.message.reply_text("❌ Пожалуйста, отправьте сумму числом, например: 5000")
        return

    if rub_amount < MIN_RUB or rub_amount > MAX_RUB:
        await update.message.reply_text(
            f"⚠️ Сумма вне допустимого лимита.\n\nДоступный диапазон: от {MIN_RUB} ₽ до {MAX_RUB} ₽."
        )
        return

    add_to_queue(user_id, rub_amount, selected_wallet, selected_type)
    wait_msg = await update.message.reply_text(
        f"🧾 Заявка принята\n\n"
        f"💳 Режим: {selected_type}\n"
        f"💸 Сумма: {rub_amount:.2f} ₽\n\n"
        f"⏳ Формирую платёж и подготавливаю ссылку..."
    )

    for _ in range(45):
        await asyncio.sleep(1)
        status, item = get_user_result(user_id)
        if status == "done" and item and item.get("link"):
            await wait_msg.edit_text(
                f"✅ Платёж успешно создан\n\n"
                f"💳 Режим: {item.get('deal_type', 'Покупка TON')}\n"
                f"🔗 Ссылка для оплаты:\n{item['link']}\n\n"
                f"После оплаты TON поступят на ваш кошелёк."
            )
            mark_sent(user_id)
            return
        if status == "error" and item:
            await wait_msg.edit_text(
                f"❌ Не удалось создать платёж\n\n"
                f"💳 Режим: {item.get('deal_type', 'Покупка TON')}\n"
                f"Причина: {item.get('error', 'неизвестно')}"
            )
            return

    await wait_msg.edit_text(
        "⏳ Платёж ещё создаётся. Если ссылка не пришла автоматически, отправьте /status."
    )


async def on_startup(app: Application):
    init_db()
    fetch_ton_rate()
    app.create_task(update_rate_loop())
    print("🟢 Основной бот запущен")


def main():
    init_db()
    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(on_startup)
        .build()
    )
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("profile", show_profile))
    app.add_handler(CommandHandler("help", lambda u, c: u.message.reply_text(help_text())))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
