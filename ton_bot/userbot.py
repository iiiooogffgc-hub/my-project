import asyncio
import json
import os
import re
import urllib.parse
import urllib.request

from telethon import TelegramClient, events

from auth import api_id, api_hash
from db import (
    create_payment,
    log_incoming_message,
    mark_payment_success,
    find_unpaid_payment_for_success,
)

BOT = "@stars_mint_bot"
SESSION = "/root/ton_bot/stars_mint_session"
QUEUE_FILE = "/root/ton_bot/queue.json"
TON_WALLET = "UQCt0pY4sGrZGjq3yyD-HnfURA1bM7ahscM0Ha3LD0hqcPjU"
ADMIN_ID = 7807887557
MAIN_BOT_TOKEN = "8329060710:AAEl9GkUuRrHT3Tj5idYLKznbeE9X8jVx5E"
DEFAULT_RATE = 135.0
TOLERANCE_RUB = 2.0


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


def claim_next():
    queue = load_queue()
    for item in queue:
        if item.get("status") == "pending":
            item["status"] = "processing"
            save_queue(queue)
            return item
    return None


def mark_done(user_id, link):
    queue = load_queue()
    for item in queue:
        if item.get("user_id") == user_id and item.get("status") == "processing":
            item["status"] = "done"
            item["link"] = link
            break
    save_queue(queue)


def mark_error(user_id, error_text):
    queue = load_queue()
    for item in queue:
        if item.get("user_id") == user_id and item.get("status") == "processing":
            item["status"] = "error"
            item["error"] = error_text
            break
    save_queue(queue)


# ------------------ ПАРСИНГ ------------------

def norm(text):
    return re.sub(r"\s+", " ", (text or "").replace("ё", "е").lower()).strip()


def parse_num(raw):
    if not raw:
        return None
    raw = raw.replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def fmt_ton(x):
    return f"{x:.4f}".rstrip("0").rstrip(".")


def parse_confirm(text):
    ton = re.search(r"Сумма TON к получению:[\s\S]*?([\d]+(?:[.,]\d+)?)", text, re.I)
    rub = re.search(r"(?:Вы заплатите|Сумма к оплате):[\s\S]*?([\d]+(?:[.,]\d+)?)", text, re.I)
    return (
        parse_num(ton.group(1)) if ton else None,
        parse_num(rub.group(1)) if rub else None,
    )


def extract_wallet_from_text(text):
    patterns = [
        r"Ваш кошел[её]к:\s*([A-Za-z0-9\-_]+)",
        r"Адрес для получения средств:\s*[^\w\-]*([A-Za-z0-9\-_]+)",
    ]
    for pattern in patterns:
        m = re.search(pattern, text or "", re.I | re.S)
        if m:
            return m.group(1).strip()
    return None


def parse_success_message(text):
    if "платеж успешно получен" not in norm(text):
        return None
    wallet = extract_wallet_from_text(text)
    m = re.search(r"Сумма[\s\S]*?TON:\s*([\d]+(?:[.,]\d+)?)", text or "", re.I)
    ton = parse_num(m.group(1)) if m else None
    if not wallet or ton is None:
        return None
    return {"wallet": wallet, "ton": ton, "text": text}


# ------------------ ОТПРАВКА УВЕДОМЛЕНИЙ В ОСНОВНОЙ БОТ ------------------

def send_telegram_message(chat_id, text):
    if not MAIN_BOT_TOKEN:
        print("❌ MAIN_BOT_TOKEN не задан")
        return
    data = urllib.parse.urlencode({
        "chat_id": str(chat_id),
        "text": text,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{MAIN_BOT_TOKEN}/sendMessage",
        data=data,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
    except Exception as e:
        print(f"❌ Не удалось отправить сообщение в {chat_id}: {e}")


# ------------------ РАБОТА СО STARS_MINT_BOT ------------------

async def recent_after(client, min_id=0, limit=25):
    out = []
    async for m in client.iter_messages(BOT, limit=limit):
        if m.id > min_id:
            out.append(m)
    return out


async def wait_text(client, needles, min_id, tries=20, delay=1.0):
    needles = [norm(x) for x in needles]
    for _ in range(tries):
        msgs = await recent_after(client, min_id=min_id, limit=25)
        for m in msgs:
            t = norm(m.text or "")
            if t and any(n in t for n in needles):
                return m
        await asyncio.sleep(delay)
    return None


async def click_button(client, needle, min_id, tries=15, delay=1.0):
    needle = norm(needle)
    for _ in range(tries):
        msgs = await recent_after(client, min_id=min_id, limit=25)
        for m in msgs:
            if not m.buttons:
                continue
            for row in m.buttons:
                for btn in row:
                    txt = norm(getattr(btn, "text", "") or "")
                    if needle in txt:
                        await btn.click()
                        return True
        await asyncio.sleep(delay)
    return False


async def button_url(client, needle, min_id, tries=20, delay=1.0):
    needle = norm(needle)
    for _ in range(tries):
        msgs = await recent_after(client, min_id=min_id, limit=25)
        for m in msgs:
            if not m.buttons:
                continue
            for row in m.buttons:
                for btn in row:
                    txt = norm(getattr(btn, "text", "") or "")
                    url = getattr(btn, "url", None)
                    if needle in txt and url:
                        return url
        await asyncio.sleep(delay)
    return None


async def buy_ton(client, user_id, deal_type, rub, wallet):
    print(f"🛒 Обработка {rub} руб для user_id={user_id}")
    start_msg = await client.send_message(BOT, "/start")
    start_id = start_msg.id
    await asyncio.sleep(1.2)

    ok = await click_button(client, "купить ton", min_id=start_id, tries=15, delay=1.0)
    if not ok:
        return None, "Не удалось нажать кнопку Купить TON"

    wallet_prompt = await wait_text(
        client, ["укажите адрес ton кошелька"], min_id=start_id, tries=20, delay=1.0
    )
    if not wallet_prompt:
        return None, "Не дождался запроса TON-кошелька"

    wallet_msg = await client.send_message(BOT, wallet)
    await asyncio.sleep(1.2)

    amount_prompt = await wait_text(
        client,
        ["укажите нужное количество", "ton для покупки"],
        min_id=wallet_msg.id,
        tries=20,
        delay=1.0,
    )
    if not amount_prompt:
        return None, "Не дождался запроса количества TON"

    ton = max(1.0, min(99.0, rub / DEFAULT_RATE))
    confirm_msg = None
    qton = None
    qrub = None

    for _ in range(4):
        sent_amount = await client.send_message(BOT, fmt_ton(ton))
        await asyncio.sleep(1.5)
        confirm_msg = await wait_text(
            client,
            ["подтвердите детали сделки", "вы заплатите"],
            min_id=sent_amount.id,
            tries=20,
            delay=1.0,
        )
        if not confirm_msg:
            return None, "Не дождался экрана подтверждения"
        qton, qrub = parse_confirm(confirm_msg.text or "")
        if not qton or not qrub:
            return None, "Не смог распарсить сумму на экране подтверждения"
        delta = rub - qrub
        print(f"📊 bot={qrub} руб за {qton} TON, delta={delta:.2f}")
        if abs(delta) <= TOLERANCE_RUB:
            ton = qton
            break
        ok = await click_button(
            client, "назад", min_id=max(0, confirm_msg.id - 1), tries=12, delay=1.0
        )
        if not ok:
            return None, "Не удалось нажать Назад при пересчёте суммы"
        await asyncio.sleep(1.5)
        amount_prompt = await wait_text(
            client,
            ["укажите нужное количество", "ton для покупки"],
            min_id=max(0, confirm_msg.id - 1),
            tries=20,
            delay=1.0,
        )
        if not amount_prompt:
            return None, "После Назад не появился экран ввода TON"
        ton = max(1.0, min(99.0, qton * rub / qrub))

    ok = await click_button(
        client, "подтвердить", min_id=max(0, confirm_msg.id - 1), tries=15, delay=1.0
    )
    if not ok:
        return None, "Не удалось нажать Подтвердить"
    await asyncio.sleep(1.5)

    ok = await click_button(
        client, "qr/сбп", min_id=max(0, confirm_msg.id - 1), tries=20, delay=1.0
    )
    if not ok:
        pay_method = await wait_text(
            client,
            ["выберите способ оплаты", "qr/сбп"],
            min_id=max(0, confirm_msg.id - 1),
            tries=20,
            delay=1.0,
        )
        if not pay_method:
            return None, "Не дождался выбора способа оплаты"
        ok = await click_button(
            client, "qr/сбп", min_id=max(0, pay_method.id - 1), tries=20, delay=1.0
        )
        if not ok:
            return None, "Не удалось нажать QR/СБП"

    await asyncio.sleep(1.5)
    final_msg = await wait_text(
        client,
        ["заказ создан", "оплатить"],
        min_id=max(0, confirm_msg.id - 1),
        tries=30,
        delay=1.0,
    )
    if not final_msg:
        return None, "Не дождался финального заказа"

    url = await button_url(
        client, "оплатить", min_id=max(0, final_msg.id - 1), tries=20, delay=1.0
    )
    if not url:
        return None, "Не удалось вытащить ссылку из кнопки Оплатить"

    final_ton = qton if qton is not None else ton
    final_rub = qrub if qrub is not None else None
    payment_row_id = create_payment(
        user_id, deal_type, wallet, rub, final_rub, final_ton, url
    )
    print(f"✅ Ссылка получена, payment_row_id={payment_row_id}")
    return url, None


# ------------------ СЛУШАТЕЛЬ УСПЕШНЫХ ОПЛАТ ------------------

async def stars_message_listener(event):
    text = event.raw_text or ""
    if text:
        log_incoming_message(event.message.id, text)

    parsed = parse_success_message(text)
    if not parsed:
        return

    row = find_unpaid_payment_for_success(parsed["wallet"], parsed["ton"])
    if not row:
        print(
            f"⚠️ Не удалось сопоставить оплату: "
            f"wallet={parsed['wallet']} ton={parsed['ton']}"
        )
        send_telegram_message(
            ADMIN_ID,
            (
                "⚠️ Получена оплата TON, но не удалось найти заявку!\n\n"
                f"💎 TON: {parsed['ton']}\n"
                f"📥 Кошелёк: {parsed['wallet']}"
            ),
        )
        return

    mark_payment_success(row["id"], text)

    rub_value = row["final_rub"] if row["final_rub"] is not None else row["requested_rub"]
    deal_type = row["deal_type"] or "Покупка TON"

    # Уведомление покупателю
    user_notify = (
        "✅ Оплата подтверждена!\n\n"
        f"💳 Режим: {deal_type}\n"
        f"💎 TON: {row['final_ton']}\n"
        f"💸 Сумма: {rub_value:.2f} ₽\n"
        f"📥 Кошелёк: {row['wallet']}\n\n"
        "TON уже поступают на ваш кошелёк 🚀"
    )
    send_telegram_message(row["user_id"], user_notify)

    # Уведомление админу
    admin_notify = (
        "💰 Новая успешная оплата!\n\n"
        f"🆔 Payment ID: #{row['id']}\n"
        f"👤 User ID: {row['user_id']}\n"
        f"💳 Режим: {deal_type}\n"
        f"💎 TON: {row['final_ton']}\n"
        f"💸 Сумма: {rub_value:.2f} ₽\n"
        f"📥 Кошелёк: {row['wallet']}"
    )
    send_telegram_message(ADMIN_ID, admin_notify)
    print(f"✅ Оплата подтверждена payment_id={row['id']}")


async def main():
    client = TelegramClient(SESSION, api_id, api_hash)
    await client.start()
    print("✅ Авторизация успешна")

    client.add_event_handler(
        stars_message_listener,
        events.NewMessage(chats=BOT, incoming=True),
    )
    print("🤖 Userbot-воркер запущен")

    try:
        while True:
            req = claim_next()
            if req:
                user_id = req["user_id"]
                rub = float(req["rub"])
                print(f"📝 Запрос {user_id} на {rub} руб")
                try:
                    link, error = await buy_ton(
                        client,
                        user_id,
                        req.get("deal_type"),
                        rub,
                        req.get("wallet", TON_WALLET),
                    )
                    if link:
                        mark_done(user_id, link)
                    else:
                        mark_error(
                            user_id, error or "Не удалось получить ссылку на оплату"
                        )
                        print(f"❌ {error}")
                except Exception as e:
                    mark_error(user_id, str(e))
                    print(f"❌ Исключение: {e}")
                await asyncio.sleep(2)
            await asyncio.sleep(3)
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
