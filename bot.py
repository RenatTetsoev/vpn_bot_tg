import os
import logging
import asyncio
from datetime import datetime, timedelta
import uuid
from decimal import Decimal

from aiogram import Bot, Dispatcher, types, F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.enums import ParseMode

from dotenv import load_dotenv
from sqlalchemy.orm import sessionmaker
from sqlalchemy import create_engine

from database import User, VPNKey, Payment, SupportTicket, Settings, SessionLocal, init_db
from xray_manager import XrayManager

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(level=logging.INFO)

# Инициализация бота
bot = Bot(token=os.getenv('BOT_TOKEN'))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Инициализация менеджера Xray
xray_manager = XrayManager()

# Получаем ID администратора и группы из переменных окружения
ADMIN_ID = int(os.getenv('ADMIN_ID', '0'))
GROUP_ID = int(os.getenv('GROUP_ID', '0'))

# Заглушки для платежей (реальная интеграция будет позже)
class CryptoBotPayment:
    def __init__(self, token):
        self.token = token
    
    async def create_invoice(self, amount_usd: float, description: str) -> dict:
        return {
            'invoice_id': 'test_invoice_123',
            'pay_url': 'https://example.com/pay',
            'status': 'active'
        }
    
    async def check_payment(self, invoice_id: str) -> dict:
        return {'status': 'paid'}

class YooKassaPayment:
    def __init__(self, shop_id, secret_key):
        self.shop_id = shop_id
        self.secret_key = secret_key
    
    async def create_payment(self, amount_rub: float, description: str) -> dict:
        return {
            'id': 'test_payment_123',
            'confirmation': {'confirmation_url': 'https://example.com/pay'},
            'status': 'pending'
        }
    
    async def check_payment(self, payment_id: str) -> dict:
        return {'status': 'succeeded'}

# Клавиатуры
def main_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(text="🔑 Получить бесплатный ключ", callback_data="get_free_key"),
        types.InlineKeyboardButton(text="💰 Купить ключ", callback_data="buy_key")
    )
    builder.row(
        types.InlineKeyboardButton(text="👥 Реферальная система", callback_data="referral"),
        types.InlineKeyboardButton(text="🆘 Техподдержка", callback_data="support")
    )
    builder.row(
        types.InlineKeyboardButton(text="ℹ️ Мои ключи", callback_data="my_keys"),
        types.InlineKeyboardButton(text="📜 Правила", callback_data="rules")
    )
    return builder.as_markup()

def payment_methods_keyboard(plan_months):
    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(text="💳 ЮKassa (Рубли)", callback_data=f"pay_yookassa_{plan_months}"),
        types.InlineKeyboardButton(text="🪙 Crypto Bot (USD)", callback_data=f"pay_crypto_{plan_months}")
    )
    builder.row(
        types.InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")
    )
    return builder.as_markup()

def back_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main"))
    return builder.as_markup()

# Состояния для FSM
class SupportStates(StatesGroup):
    waiting_for_message = State()
    waiting_for_admin_reply = State()

# Функция для обработки успешной оплаты
async def process_successful_payment(user_id, months, payment_system):
    db = SessionLocal()
    user = db.query(User).filter_by(telegram_id=user_id).first()
    
    if not user:
        db.close()
        return
    
    # Генерируем ключ
    key_uuid, config_text = xray_manager.generate_key(email=f"paid_{user.telegram_id}_{months}m_{uuid.uuid4().hex[:4]}")
    
    expires_at = datetime.now() + timedelta(days=30 * months)
    
    new_key = VPNKey(
        user_id=user.id,
        key_uuid=key_uuid,
        config_text=config_text,
        expires_at=expires_at,
        is_free_trial=False
    )
    db.add(new_key)
    db.commit()
    
    # Отправляем сообщение пользователю
    await bot.send_message(
        user_id,
        f"✅ <b>Оплата прошла успешно!</b>\n\n"
        f"🔑 <b>Ваш ключ на {months} мес.:</b>\n"
        f"<code>{config_text}</code>\n\n"
        f"📅 Действует до: {expires_at.strftime('%d.%m.%Y %H:%M')}\n\n"
        f"⚠️ <b>Важно:</b> Ключ работает только на ОДНОМ устройстве! "
        f"При подключении с другого устройства ключ будет заблокирован.",
        parse_mode=ParseMode.HTML
    )
    
    # Проверяем реферальный бонус
    if user.referrer_id and not user.referral_bonus_used:
        referrer = db.query(User).filter_by(telegram_id=user.referrer_id).first()
        if referrer:
            referrer_free_key = db.query(VPNKey).filter_by(
                user_id=referrer.id,
                is_free_trial=True,
                is_active=True
            ).first()
            
            if referrer_free_key and not referrer_free_key.is_expired():
                referrer_free_key.expires_at += timedelta(days=2)
                user.referral_bonus_used = True
                db.commit()
                
                await bot.send_message(
                    user.referrer_id,
                    "🎉 <b>Бонус активирован!</b>\n\n"
                    "По вашей реферальной ссылке зарегистрировался новый пользователь и совершил покупку.\n"
                    "Ваш бесплатный ключ продлен на +2 дня!",
                    parse_mode=ParseMode.HTML
                )
    
    db.close()

# Обработчики команд
@dp.message(Command("start"))
async def cmd_start(message: Message):
    db = SessionLocal()
    
    user = db.query(User).filter_by(telegram_id=message.from_user.id).first()
    
    if not user:
        referrer_id = None
        args = message.text.split()
        if len(args) > 1 and args[1].startswith('ref_'):
            try:
                referrer_id = int(args[1].split('_')[1])
                referrer = db.query(User).filter_by(telegram_id=referrer_id).first()
                if not referrer:
                    referrer_id = None
            except:
                referrer_id = None
        
        user = User(
            telegram_id=message.from_user.id,
            username=message.from_user.username,
            first_name=message.from_user.first_name,
            last_name=message.from_user.last_name,
            referrer_id=referrer_id
        )
        db.add(user)
        db.commit()
        
        welcome_text = (
            f"👋 Привет, {message.from_user.first_name}!\n\n"
            "Добро пожаловать в VPN бот! 🚀\n\n"
            "🎁 Вы можете получить 1 бесплатный ключ на 48 часов.\n"
            "💳 После тестового периода можно приобрести подписку:\n"
            "• 1 месяц — 100₽ / 1.5$\n"
            "• 3 месяца — 250₽ / 3.3$\n"
            "• 6 месяцев — 500₽ / 6.5$\n"
            "• 12 месяцев — 1000₽ / 13$\n\n"
            "⚠️ <b>Важно:</b> 1 ключ = 1 устройство. При подключении с другого устройства ключ блокируется.\n"
            "Используйте кнопки ниже для навигации:"
        )
    else:
        welcome_text = (
            f"👋 С возвращением, {message.from_user.first_name}!\n\n"
            "Добро пожаловать в VPN бот! 🚀\n\n"
            "🎁 Вы можете получить 1 бесплатный ключ на 48 часов.\n"
            "💳 После тестового периода можно приобрести подписку:\n"
            "• 1 месяц — 100₽ / 1.5$\n"
            "• 3 месяца — 250₽ / 3.3$\n"
            "• 6 месяцев — 500₽ / 6.5$\n"
            "• 12 месяцев — 1000₽ / 13$\n\n"
            "⚠️ <b>Важно:</b> 1 ключ = 1 устройство. При подключении с другого устройства ключ блокируется.\n"
            "Используйте кнопки ниже для навигации:"
        )
    
    db.close()
    
    await message.answer(
        welcome_text,
        reply_markup=main_keyboard(),
        parse_mode=ParseMode.HTML
    )

@dp.callback_query(lambda c: c.data == "back_to_main")
async def back_to_main(callback: CallbackQuery):
    await callback.answer()
    
    db = SessionLocal()
    user = db.query(User).filter_by(telegram_id=callback.from_user.id).first()
    db.close()
    
    welcome_text = (
        f"👋 С возвращением, {callback.from_user.first_name}!\n\n"
        "Добро пожаловать в VPN бот! 🚀\n\n"
        "🎁 Вы можете получить 1 бесплатный ключ на 48 часов.\n"
        "💳 После тестового периода можно приобрести подписку:\n"
        "• 1 месяц — 100₽ / 1.5$\n"
        "• 3 месяца — 250₽ / 3.3$\n"
        "• 6 месяцев — 500₽ / 6.5$\n"
        "• 12 месяцев — 1000₽ / 13$\n\n"
        "⚠️ <b>Важно:</b> 1 ключ = 1 устройство. При подключении с другого устройства ключ блокируется.\n"
        "Используйте кнопки ниже для навигации:"
    )
    
    await callback.message.edit_text(
        welcome_text,
        reply_markup=main_keyboard(),
        parse_mode=ParseMode.HTML
    )

@dp.callback_query(lambda c: c.data == "rules")
async def show_rules(callback: CallbackQuery):
    rules_text = (
        "📜 <b>Правила использования сервиса</b>\n\n"
        "1️⃣ <b>Ответственность</b>\n"
        "Используя наш сервис, вы несете полную ответственность за свои действия. "
        "Разработчик не несет ответственности за нарушение вами законодательства.\n\n"
        "2️⃣ <b>Оплата и возвраты</b>\n"
        "• Совершая покупку, вы соглашаетесь с условиями сервиса\n"
        "• Возврат средств возможен только в течение 24 часов после покупки "
        "при отсутствии подключений\n"
        "• В случае блокировки ключа за нарушение правил, возврат не производится\n\n"
        "3️⃣ <b>Работа сервиса</b>\n"
        "• 1 ключ = 1 устройство\n"
        "• При подключении с другого устройства ключ автоматически блокируется\n"
        "• Администрация оставляет за собой право заблокировать ключ "
        "при подозрении на мошенничество\n\n"
        "4️⃣ <b>Форс-мажор</b>\n"
        "Разработчик не несет ответственности за временные неполадки в работе бота, "
        "блокировку сервера провайдером или другие технические проблемы.\n\n"
        "Используя сервис, вы автоматически соглашаетесь с данными правилами."
    )
    
    await callback.answer()
    await callback.message.edit_text(
        rules_text,
        reply_markup=back_keyboard(),
        parse_mode=ParseMode.HTML
    )

@dp.callback_query(lambda c: c.data == "get_free_key")
async def get_free_key(callback: CallbackQuery):
    db = SessionLocal()
    user = db.query(User).filter_by(telegram_id=callback.from_user.id).first()
    
    if not user:
        await callback.answer("Ошибка: пользователь не найден", show_alert=True)
        db.close()
        return
    
    # Проверяем, есть ли уже активный бесплатный ключ
    free_key = db.query(VPNKey).filter_by(
        user_id=user.id, 
        is_free_trial=True,
        is_active=True
    ).first()
    
    if free_key:
        if free_key.is_expired():
            # Если истек, деактивируем и даем новый
            free_key.is_active = False
            db.commit()
        else:
            # Если еще активен
            days = free_key.days_left()
            hours = (free_key.expires_at - datetime.now()).seconds // 3600
            
            await callback.answer()
            await callback.message.edit_text(
                f"🎁 У вас уже есть активный бесплатный ключ!\n"
                f"Осталось: {days} дн. {hours} ч.\n\n"
                f"🔑 <code>{free_key.config_text}</code>\n\n"
                f"Скопируйте эту строку и вставьте в приложение (v2ray, Nekobox и т.д.)",
                parse_mode=ParseMode.HTML,
                reply_markup=back_keyboard()
            )
            db.close()
            return
    
    # Получаем настройки
    settings = db.query(Settings).first()
    if not settings:
        settings = Settings()
        db.add(settings)
        db.commit()
    
    try:
        # Генерируем новый ключ
        key_uuid, config_text = xray_manager.generate_key(email=f"free_{user.telegram_id}_{uuid.uuid4().hex[:4]}")
        
        expires_at = datetime.now() + timedelta(hours=settings.free_trial_hours)
        
        new_key = VPNKey(
            user_id=user.id,
            key_uuid=key_uuid,
            config_text=config_text,
            expires_at=expires_at,
            is_free_trial=True
        )
        db.add(new_key)
        db.commit()
        
        await callback.answer()
        await callback.message.edit_text(
            f"🎉 <b>Ваш бесплатный ключ на {settings.free_trial_hours} часов:</b>\n\n"
            f"<code>{config_text}</code>\n\n"
            f"📅 Действует до: {expires_at.strftime('%d.%m.%Y %H:%M')}\n\n"
            f"⚠️ <b>Важно:</b> Ключ работает только на ОДНОМ устройстве! "
            f"При подключении с другого устройства ключ будет заблокирован.\n\n"
            f"Скопируйте строку выше и вставьте в приложение (v2ray, Nekobox и т.д.)",
            parse_mode=ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        
    except Exception as e:
        # Логируем ошибку
        print(f"❌ Ошибка при генерации ключа: {e}")
        await callback.answer(f"Ошибка при генерации ключа. Попробуйте позже.", show_alert=True)
    
    db.close()

@dp.callback_query(lambda c: c.data == "buy_key")
async def buy_key_menu(callback: CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(text="1 месяц - 100₽ / 1.5$", callback_data="plan_1"),
        types.InlineKeyboardButton(text="3 месяца - 250₽ / 3.3$", callback_data="plan_3")
    )
    builder.row(
        types.InlineKeyboardButton(text="6 месяцев - 500₽ / 6.5$", callback_data="plan_6"),
        types.InlineKeyboardButton(text="12 месяцев - 1000₽ / 13$", callback_data="plan_12")
    )
    builder.row(
        types.InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_main")
    )
    
    await callback.answer()
    await callback.message.edit_text(
        "💰 <b>Выберите тариф:</b>\n\n"
        "• 1 месяц — 100₽ / 1.5$\n"
        "• 3 месяца — 250₽ / 3.3$\n"
        "• 6 месяцев — 500₽ / 6.5$\n"
        "• 12 месяцев — 1000₽ / 13$\n\n"
        "После выбора тарифа вы сможете выбрать способ оплаты.",
        parse_mode=ParseMode.HTML,
        reply_markup=builder.as_markup()
    )

@dp.callback_query(lambda c: c.data.startswith('plan_'))
async def select_plan(callback: CallbackQuery):
    months = int(callback.data.split('_')[1])
    
    prices = {
        1: {"rub": 100, "usd": 1.5},
        3: {"rub": 250, "usd": 3.3},
        6: {"rub": 500, "usd": 6.5},
        12: {"rub": 1000, "usd": 13}
    }
    
    price = prices[months]
    
    await callback.answer()
    await callback.message.edit_text(
        f"<b>Тариф: {months} мес.</b>\n"
        f"Сумма: {price['rub']}₽ / {price['usd']}$\n\n"
        f"Выберите способ оплаты:",
        parse_mode=ParseMode.HTML,
        reply_markup=payment_methods_keyboard(months)
    )

@dp.callback_query(lambda c: c.data.startswith('pay_yookassa_'))
async def pay_yookassa(callback: CallbackQuery, state: FSMContext):
    months = int(callback.data.split('_')[2])
    
    prices = {1: 100, 3: 250, 6: 500, 12: 1000}
    amount = prices[months]
    
    if not os.getenv('YKASSA_SHOP_ID') or not os.getenv('YKASSA_SECRET_KEY'):
        await callback.answer(
            "ЮKassa временно недоступна. Используйте Crypto Bot или попробуйте позже.", 
            show_alert=True
        )
        return
    
    yk = YooKassaPayment(
        os.getenv('YKASSA_SHOP_ID'),
        os.getenv('YKASSA_SECRET_KEY')
    )
    
    try:
        payment = await yk.create_payment(
            amount,
            f"Оплата VPN подписки на {months} мес."
        )
        
        db = SessionLocal()
        user = db.query(User).filter_by(telegram_id=callback.from_user.id).first()
        
        new_payment = Payment(
            user_id=user.id,
            amount=amount,
            currency='RUB',
            payment_system='yookassa',
            payment_id=payment['id'],
            plan_months=months
        )
        db.add(new_payment)
        db.commit()
        
        await state.update_data(payment_id=payment['id'], payment_system='yookassa', months=months)
        
        confirmation_url = payment['confirmation']['confirmation_url']
        
        builder = InlineKeyboardBuilder()
        builder.row(types.InlineKeyboardButton(text="💳 Оплатить", url=confirmation_url))
        builder.row(types.InlineKeyboardButton(text="✅ Проверить оплату", callback_data=f"check_payment_{payment['id']}"))
        builder.row(types.InlineKeyboardButton(text="🔙 Отмена", callback_data="back_to_main"))
        
        await callback.answer()
        await callback.message.edit_text(
            f"<b>Счет на оплату создан!</b>\n\n"
            f"Сумма: {amount}₽\n"
            f"Тариф: {months} мес.\n\n"
            f"Нажмите кнопку Оплатить для перехода на страницу оплаты.\n"
            f"После оплаты нажмите Проверить оплату.",
            parse_mode=ParseMode.HTML,
            reply_markup=builder.as_markup()
        )
        
    except Exception as e:
        logging.error(f"Ошибка создания платежа: {e}")
        await callback.answer("Ошибка создания платежа", show_alert=True)
    
    db.close()

@dp.callback_query(lambda c: c.data.startswith('pay_crypto_'))
async def pay_crypto(callback: CallbackQuery, state: FSMContext):
    months = int(callback.data.split('_')[2])
    
    prices = {1: 1.5, 3: 3.3, 6: 6.5, 12: 13}
    amount = prices[months]
    
    crypto = CryptoBotPayment(os.getenv('CRYPTOBOT_TOKEN'))
    
    try:
        invoice = await crypto.create_invoice(
            amount,
            f"VPN subscription {months} months"
        )
        
        db = SessionLocal()
        user = db.query(User).filter_by(telegram_id=callback.from_user.id).first()
        
        new_payment = Payment(
            user_id=user.id,
            amount=amount,
            currency='USD',
            payment_system='crypto_bot',
            payment_id=str(invoice['invoice_id']),
            plan_months=months
        )
        db.add(new_payment)
        db.commit()
        
        await state.update_data(payment_id=str(invoice['invoice_id']), payment_system='crypto_bot', months=months)
        
        pay_url = invoice['pay_url']
        
        builder = InlineKeyboardBuilder()
        builder.row(types.InlineKeyboardButton(text="🪙 Оплатить", url=pay_url))
        builder.row(types.InlineKeyboardButton(text="✅ Проверить оплату", callback_data=f"check_payment_{invoice['invoice_id']}"))
        builder.row(types.InlineKeyboardButton(text="🔙 Отмена", callback_data="back_to_main"))
        
        await callback.answer()
        await callback.message.edit_text(
            f"<b>Счет на оплату создан!</b>\n\n"
            f"Сумма: {amount}$\n"
            f"Тариф: {months} мес.\n\n"
            f"Нажмите кнопку Оплатить для перехода в Crypto Bot.\n"
            f"После оплаты нажмите Проверить оплату.",
            parse_mode=ParseMode.HTML,
            reply_markup=builder.as_markup()
        )
        
    except Exception as e:
        logging.error(f"Ошибка создания счета: {e}")
        await callback.answer("Ошибка создания счета", show_alert=True)
    
    db.close()

@dp.callback_query(lambda c: c.data.startswith('check_payment_'))
async def check_payment(callback: CallbackQuery, state: FSMContext):
    payment_id = callback.data.replace('check_payment_', '')
    
    db = SessionLocal()
    payment = db.query(Payment).filter_by(payment_id=payment_id).first()
    
    if not payment:
        await callback.answer("Платеж не найден", show_alert=True)
        db.close()
        return
    
    if payment.status == 'paid':
        await callback.answer("Платеж уже обработан", show_alert=True)
        db.close()
        return
    
    if payment.payment_system == 'yookassa':
        yk = YooKassaPayment(
            os.getenv('YKASSA_SHOP_ID'),
            os.getenv('YKASSA_SECRET_KEY')
        )
        
        try:
            result = await yk.check_payment(payment_id)
            if result.get('status') == 'succeeded':
                payment.status = 'paid'
                payment.paid_at = datetime.now()
                db.commit()
                
                await process_successful_payment(callback.from_user.id, payment.plan_months, 'yookassa')
                
                await callback.answer("✅ Оплата подтверждена! Ключ отправлен.", show_alert=True)
                
                await callback.message.edit_text(
                    "✅ <b>Оплата прошла успешно!</b>\n"
                    "Ключ отправлен в личные сообщения.",
                    parse_mode=ParseMode.HTML,
                    reply_markup=back_keyboard()
                )
            else:
                await callback.answer("❌ Платеж не найден или не оплачен", show_alert=True)
        except Exception as e:
            await callback.answer(f"Ошибка проверки: {e}", show_alert=True)
    
    elif payment.payment_system == 'crypto_bot':
        crypto = CryptoBotPayment(os.getenv('CRYPTOBOT_TOKEN'))
        
        try:
            result = await crypto.check_payment(payment_id)
            if result and result.get('status') == 'paid':
                payment.status = 'paid'
                payment.paid_at = datetime.now()
                db.commit()
                
                await process_successful_payment(callback.from_user.id, payment.plan_months, 'crypto_bot')
                
                await callback.answer("✅ Оплата подтверждена! Ключ отправлен.", show_alert=True)
                
                await callback.message.edit_text(
                    "✅ <b>Оплата прошла успешно!</b>\n"
                    "Ключ отправлен в личные сообщения.",
                    parse_mode=ParseMode.HTML,
                    reply_markup=back_keyboard()
                )
            else:
                await callback.answer("❌ Платеж не найден или не оплачен", show_alert=True)
        except Exception as e:
            await callback.answer(f"Ошибка проверки: {e}", show_alert=True)
    
    db.close()

@dp.callback_query(lambda c: c.data == "referral")
async def referral_system(callback: CallbackQuery):
    user_id = callback.from_user.id
    bot_info = await bot.get_me()
    bot_username = bot_info.username
    
    referral_link = f"https://t.me/{bot_username}?start=ref_{user_id}"
    
    db = SessionLocal()
    user = db.query(User).filter_by(telegram_id=user_id).first()
    
    if not user:
        db.close()
        return
    
    referrals_count = db.query(User).filter_by(referrer_id=user_id).count()
    
    free_key = db.query(VPNKey).filter_by(
        user_id=user.id,
        is_free_trial=True,
        is_active=True
    ).first()
    
    bonus_status = "✅ Доступен" if (free_key and not free_key.is_expired()) else "❌ Недоступен (нужен активный бесплатный ключ)"
    
    await callback.answer()
    await callback.message.edit_text(
        "👥 <b>Реферальная система</b>\n\n"
        "Приглашайте друзей и получайте бонусы!\n\n"
        "🎁 <b>Как это работает:</b>\n"
        "• Отправьте другу вашу реферальную ссылку\n"
        "• Друг регистрируется в боте по вашей ссылке\n"
        "• Когда друг совершит первую покупку, ВАШ бесплатный ключ продлевается на +2 дня\n\n"
        f"📊 <b>Ваша статистика:</b>\n"
        f"• Приглашено друзей: {referrals_count}\n"
        f"• Бонус за рефералов: {bonus_status}\n\n"
        f"🔗 <b>Ваша реферальная ссылка:</b>\n"
        f"<code>{referral_link}</code>\n\n"
        "Копируйте ссылку и делитесь с друзьями!",
        parse_mode=ParseMode.HTML,
        reply_markup=back_keyboard()
    )
    
    db.close()

@dp.callback_query(lambda c: c.data == "my_keys")
async def my_keys(callback: CallbackQuery):
    db = SessionLocal()
    user = db.query(User).filter_by(telegram_id=callback.from_user.id).first()
    
    if not user:
        db.close()
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    
    # Получаем все ключи пользователя
    keys = db.query(VPNKey).filter_by(user_id=user.id).all()
    active_keys = []
    
    # Проверяем каждый ключ на актуальность
    for key in keys:
        if key.is_active and not key.is_expired():
            active_keys.append(key)
        elif key.is_active and key.is_expired():
            key.is_active = False
            db.commit()
    
    if not active_keys:
        await callback.answer()
        await callback.message.edit_text(
            "У вас пока нет активных ключей.\n\n"
            "Вы можете получить бесплатный ключ на 48 часов или приобрести подписку.",
            reply_markup=back_keyboard()
        )
        db.close()
        return
    
    text = "🔑 <b>Ваши активные ключи:</b>\n\n"
    
    for i, key in enumerate(active_keys, 1):
        key_type = "Бесплатный" if key.is_free_trial else "Платный"
        expires = key.expires_at.strftime('%d.%m.%Y %H:%M')
        
        text += f"<b>Ключ #{i}</b> ({key_type})\n"
        text += f"📅 Действует до: {expires}\n"
        text += f"<code>{key.config_text}</code>\n\n"
    
    db.close()
    
    await callback.answer()
    await callback.message.edit_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=back_keyboard()
    )

@dp.callback_query(lambda c: c.data == "support")
async def support_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SupportStates.waiting_for_message)
    
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text="🔙 Отмена", callback_data="back_to_main"))
    
    await callback.answer()
    await callback.message.edit_text(
        "🆘 <b>Техническая поддержка</b>\n\n"
        "Опишите вашу проблему или вопрос одним сообщением.\n"
        "Мы постараемся ответить как можно скорее!\n\n"
        "⚠️ <i>Отправьте сообщение или нажмите кнопку Отмена</i>",
        parse_mode=ParseMode.HTML,
        reply_markup=builder.as_markup()
    )

@dp.message(SupportStates.waiting_for_message)
async def support_get_message(message: Message, state: FSMContext):
    db = SessionLocal()
    user = db.query(User).filter_by(telegram_id=message.from_user.id).first()
    
    if not user:
        await message.answer("Ошибка: пользователь не найден")
        db.close()
        await state.clear()
        return
    
    ticket = SupportTicket(
        user_id=user.id,
        message=message.text
    )
    db.add(ticket)
    db.commit()
    
    if ADMIN_ID:
        builder = InlineKeyboardBuilder()
        builder.row(types.InlineKeyboardButton(text="✏️ Ответить", callback_data=f"reply_ticket_{ticket.id}"))
        
        await bot.send_message(
            ADMIN_ID,
            f"🆘 <b>Новое обращение в поддержку</b>\n\n"
            f"От: {message.from_user.full_name} (@{message.from_user.username})\n"
            f"ID: {message.from_user.id}\n"
            f"Ticket ID: {ticket.id}\n\n"
            f"Сообщение: {message.text}",
            parse_mode=ParseMode.HTML,
            reply_markup=builder.as_markup()
        )
    
    if GROUP_ID:
        short_msg = message.text[:100] + "..." if len(message.text) > 100 else message.text
        await bot.send_message(
            GROUP_ID,
            f"🆘 <b>Новое обращение #{ticket.id}</b>\n"
            f"От: {message.from_user.full_name}\n"
            f"Сообщение: {short_msg}",
            parse_mode=ParseMode.HTML
        )
    
    await message.answer(
        "✅ Ваше сообщение отправлено в поддержку!\n"
        "Мы ответим вам в ближайшее время.",
        reply_markup=main_keyboard()
    )
    
    await state.clear()
    db.close()

@dp.callback_query(lambda c: c.data.startswith('reply_ticket_'))
async def admin_reply_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("У вас нет прав администратора", show_alert=True)
        return
    
    ticket_id = int(callback.data.split('_')[2])
    
    await state.update_data(ticket_id=ticket_id)
    await state.set_state(SupportStates.waiting_for_admin_reply)
    
    await callback.answer()
    await callback.message.answer(
        f"✏️ Введите ответ для тикета #{ticket_id}:"
    )

@dp.message(SupportStates.waiting_for_admin_reply)
async def admin_send_reply(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        await state.clear()
        return
    
    data = await state.get_data()
    ticket_id = data.get('ticket_id')
    
    db = SessionLocal()
    ticket = db.query(SupportTicket).filter_by(id=ticket_id).first()
    
    if ticket:
        ticket.admin_reply = message.text
        ticket.replied_at = datetime.now()
        ticket.is_resolved = True
        db.commit()
        
        user = db.query(User).filter_by(id=ticket.user_id).first()
        
        if user:
            await bot.send_message(
                user.telegram_id,
                f"📬 <b>Ответ от поддержки</b>\n\n"
                f"Ваш вопрос: {ticket.message}\n\n"
                f"Ответ: {message.text}",
                parse_mode=ParseMode.HTML
            )
            
            await message.answer("✅ Ответ отправлен пользователю!")
    
    db.close()
    await state.clear()

@dp.message()
async def echo(message: Message):
    await message.answer(
        "Используйте кнопки меню для навигации:",
        reply_markup=main_keyboard()
    )

async def main():
    # Инициализация БД
    init_db()
    
    print("✅ Бот запущен и готов к работе!")
    print(f"👤 Администратор ID: {ADMIN_ID}")
    print(f"👥 Группа ID: {GROUP_ID}")
    
    # Запуск бота
    await dp.start_polling(bot)

if __name__ == '__main__':
    asyncio.run(main())
