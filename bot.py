import asyncio
import logging
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import quote

from telegram import (
    BotCommand,
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonCommands,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from catalog import CATALOG, CURRENCY
from config import ADMIN_USERNAME, BOT_TOKEN, MANAGER_CHAT_ID

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

MENU_BUTTON = "🛒 Каталог"


def format_price(price: int) -> str:
    return f"{price:,}".replace(",", " ")


def catalog_button_label(product_id: str) -> str:
    item = CATALOG[product_id]
    emoji = item.get("emoji", "💨")
    return f"{emoji} {item['name']}  •  {format_price(item['price'])} {CURRENCY}"


def persistent_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[KeyboardButton(MENU_BUTTON)]],
        resize_keyboard=True,
        is_persistent=True,
    )


def main_menu_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(catalog_button_label(product_id), callback_data=product_id)
        for product_id in CATALOG
    ]
    return InlineKeyboardMarkup([buttons])


def product_keyboard(product_id: str) -> InlineKeyboardMarkup:
    product = CATALOG[product_id]
    buttons = []

    for index, flavor in enumerate(product["flavors"]):
        if flavor["in_stock"]:
            label = f"🛒 {flavor['name']}"
            buttons.append(
                [
                    InlineKeyboardButton(
                        label,
                        callback_data=f"order:{product_id}:{index}",
                    )
                ]
            )

    buttons.append([InlineKeyboardButton("◀️ Назад", callback_data="menu")])
    return InlineKeyboardMarkup(buttons)


def format_product_text(product_id: str) -> str:
    product = CATALOG[product_id]
    lines = [
        f"💨 <b>{product['name']}</b>",
        f"📦 {product['puffs']}",
        f"💰 Цена: <b>{product['price']} {CURRENCY}</b>",
        "",
        "<b>Вкусы:</b>",
    ]

    for flavor in product["flavors"]:
        if flavor["in_stock"]:
            lines.append(f"✅ {flavor['name']}")
        else:
            lines.append(f"❌ {flavor['name']} — нет в наличии")

    lines.append("")
    lines.append("Нажми на вкус, чтобы оформить заказ 👇")
    return "\n".join(lines)


def catalog_intro_text() -> str:
    lines = ["Выбери модель 👇", ""]
    for item in CATALOG.values():
        emoji = item.get("emoji", "💨")
        lines.append(f"{emoji} <b>{item['name']}</b> — {item['puffs']}")
    return "\n".join(lines)


async def send_catalog(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message or update.effective_message
    if not message:
        return

    await message.reply_text(
        catalog_intro_text(),
        reply_markup=main_menu_keyboard(),
        parse_mode="HTML",
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message or update.effective_message
    if not message:
        return

    user = update.effective_user
    if user and is_manager(user):
        await message.reply_text(
            "👋 <b>Менеджер подключён</b>\n\n"
            f"Твой ID: <code>{user.id}</code>\n\n"
            "Добавь его в Render → Environment:\n"
            f"<code>MANAGER_CHAT_ID={user.id}</code>\n\n"
            "После этого заказы будут приходить сюда автоматически.",
            parse_mode="HTML",
        )

    await message.reply_text(
        "Привет! 👋\n\n"
        "Магазин <b>WAKA</b>\n"
        "Кнопка <b>Каталог</b> всегда внизу 👇",
        reply_markup=persistent_keyboard(),
        parse_mode="HTML",
    )
    await send_catalog(update, context)


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    await update.message.reply_text(f"Твой Telegram ID:\n<code>{user.id}</code>", parse_mode="HTML")


async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    text = catalog_intro_text()
    await query.edit_message_text(
        text,
        reply_markup=main_menu_keyboard(),
        parse_mode="HTML",
    )


async def show_product(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    product_id = query.data
    if product_id not in CATALOG:
        return

    await query.edit_message_text(
        format_product_text(product_id),
        reply_markup=product_keyboard(product_id),
        parse_mode="HTML",
    )


def format_order_message(product_name: str, flavor_name: str, price: int) -> str:
    return (
        "Здравствуйте! Хочу заказать:\n\n"
        f"Модель: {product_name}\n"
        f"Вкус: {flavor_name}\n"
        f"Цена: {format_price(price)} {CURRENCY}\n\n"
        "Готов оплатить."
    )


def is_manager(user) -> bool:
    if not user or not user.username:
        return False
    admin = ADMIN_USERNAME.lstrip("@").lower()
    return user.username.lower() == admin


def manager_chat_id() -> str:
    if MANAGER_CHAT_ID:
        return MANAGER_CHAT_ID
    return ADMIN_USERNAME.lstrip("@")


def manager_order_url(product_name: str, flavor_name: str, price: int) -> str:
    username = ADMIN_USERNAME.lstrip("@")
    message = format_order_message(product_name, flavor_name, price)
    encoded = quote(message, safe="")
    return f"https://t.me/{username}?text={encoded}"


def order_keyboard(product_id: str, product: dict, flavor: dict) -> InlineKeyboardMarkup:
    order_text = format_order_message(product["name"], flavor["name"], product["price"])
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "💬 Написать менеджеру",
                    url=manager_order_url(product["name"], flavor["name"], product["price"]),
                )
            ],
            [
                InlineKeyboardButton(
                    "📋 Скопировать текст заказа",
                    copy_text=CopyTextButton(text=order_text),
                )
            ],
            [InlineKeyboardButton("◀️ К вкусам", callback_data=product_id)],
            [InlineKeyboardButton("🏠 В меню", callback_data="menu")],
        ]
    )


async def notify_manager(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    product: dict,
    flavor: dict,
) -> None:
    user = update.effective_user
    if not user:
        return

    client_name = user.full_name or "Без имени"
    client_username = f"@{user.username}" if user.username else "нет username"

    text = (
        "🛒 <b>Новый заказ</b>\n\n"
        f"Модель: <b>{product['name']}</b>\n"
        f"Вкус: <b>{flavor['name']}</b>\n"
        f"Цена: <b>{format_price(product['price'])} {CURRENCY}</b>\n\n"
        f"Клиент: <b>{client_name}</b>\n"
        f"Username: {client_username}\n"
        f"ID: <code>{user.id}</code>"
    )

    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("💬 Написать клиенту", url=f"tg://user?id={user.id}")]]
    )

    try:
        await context.bot.send_message(
            chat_id=manager_chat_id(),
            text=text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except Exception as error:
        logger.warning("Не удалось уведомить менеджера: %s", error)


async def order_flavor(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    _, product_id, flavor_index = query.data.split(":")
    product = CATALOG[product_id]
    flavor = product["flavors"][int(flavor_index)]

    await notify_manager(update, context, product, flavor)

    text = (
        f"✅ <b>Заказ</b>\n\n"
        f"Модель: {product['name']}\n"
        f"Вкус: {flavor['name']}\n"
        f"Цена: {format_price(product['price'])} {CURRENCY}\n\n"
        f"Нажми <b>Написать менеджеру</b> 👇\n"
        f"Откроется чат — текст заказа уже будет готов.\n"
        f"Останется нажать <b>Отправить</b>."
    )

    keyboard = order_keyboard(product_id, product, flavor)

    await query.edit_message_text(text, reply_markup=keyboard, parse_mode="HTML")


async def unknown_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message:
        return

    logger.info("Неизвестное сообщение: %s", message.text or message.caption or "[медиа]")

    await message.reply_text(
        "🔍 <b>Запрос вне каталога</b>\n\n"
        "Я — витрина WAKA: модели, вкусы и цены. "
        "Свободный текст пока не разбираю.\n\n"
        "Чтобы открыть ассортимент:\n"
        "• кнопка <b>🛒 Каталог</b> внизу\n"
        "• команды /start или /menu\n\n"
        "Оформить заказ можно через каталог — выбери вкус и нажми <b>Написать менеджеру</b>.",
        reply_markup=main_menu_keyboard(),
        parse_mode="HTML",
    )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Ошибка бота", exc_info=context.error)


def start_health_server() -> None:
    port = int(os.environ.get("PORT", "10000"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format, *args):
            return

    server = HTTPServer(("0.0.0.0", port), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    logger.info("Health server on port %s", port)


async def setup_bot(application: Application) -> None:
    await application.bot.set_my_commands(
        [
            BotCommand("start", "Открыть каталог"),
            BotCommand("menu", "Меню"),
        ]
    )
    await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())


def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit(
            "Нет BOT_TOKEN. Создай файл .env и вставь токен от @BotFather"
        )

    app = Application.builder().token(BOT_TOKEN).post_init(setup_bot).build()
    app.add_error_handler(on_error)

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menu", send_catalog))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(MessageHandler(filters.Regex(f"^{MENU_BUTTON}$"), send_catalog))
    app.add_handler(CallbackQueryHandler(menu, pattern="^menu$"))
    app.add_handler(CallbackQueryHandler(order_flavor, pattern=r"^order:"))
    app.add_handler(CallbackQueryHandler(show_product, pattern=r"^waka_"))
    app.add_handler(
        MessageHandler(
            filters.COMMAND & ~filters.Regex(r"^/(start|menu)(@\w+)?$"),
            unknown_input,
        )
    )
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & ~filters.Regex(f"^{MENU_BUTTON}$"),
            unknown_input,
        )
    )
    app.add_handler(MessageHandler(~filters.COMMAND & ~filters.TEXT, unknown_input))

    if os.environ.get("PORT"):
        start_health_server()

    logger.info("Бот запущен")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    main()
