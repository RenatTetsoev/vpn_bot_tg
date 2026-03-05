import os
from sqlalchemy import create_engine, Column, Integer, String, BigInteger, Boolean, DateTime, Float, Text, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from datetime import datetime
import pytz
from dotenv import load_dotenv

# Загружаем переменные окружения из .env файла
load_dotenv()

# Время для Москвы (используем только для создания записей)
moscow_tz = pytz.timezone('Europe/Moscow')

# Получаем переменные окружения с значениями по умолчанию
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = os.getenv('DB_PORT', '5432')
DB_NAME = os.getenv('DB_NAME', 'vpn_bot_db')
DB_USER = os.getenv('DB_USER', 'vpn_bot_user')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')

# Преобразуем порт в строку, убираем возможные пробелы и проверяем
DB_PORT = str(DB_PORT).strip()
if DB_PORT == 'None' or not DB_PORT:
    DB_PORT = '5432'

# Формируем URL для подключения к базе данных
DATABASE_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# Создаем движок SQLAlchemy
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    
    id = Column(Integer, primary_key=True)
    telegram_id = Column(BigInteger, unique=True, nullable=False)
    username = Column(String)
    first_name = Column(String)
    last_name = Column(String)
    registered_at = Column(DateTime, default=lambda: datetime.now(moscow_tz).replace(tzinfo=None))
    is_admin = Column(Boolean, default=False)
    is_blocked = Column(Boolean, default=False)
    
    # Реферальная система
    referrer_id = Column(BigInteger, nullable=True)
    referral_bonus_used = Column(Boolean, default=False)
    
    # Связи
    keys = relationship("VPNKey", back_populates="user")
    payments = relationship("Payment", back_populates="user")
    support_tickets = relationship("SupportTicket", back_populates="user")

class VPNKey(Base):
    __tablename__ = 'vpn_keys'
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'))
    key_uuid = Column(String, unique=True, nullable=False)
    config_text = Column(Text)
    expires_at = Column(DateTime, nullable=False)
    is_active = Column(Boolean, default=True)
    is_free_trial = Column(Boolean, default=False)
    device_id = Column(String, nullable=True)
    
    user = relationship("User", back_populates="keys")
    
    def is_expired(self):
        """Проверка, истек ли ключ"""
        # Приводим текущее время к тому же формату, что и в БД (без часового пояса)
        now = datetime.now().replace(tzinfo=None)
        expires = self.expires_at.replace(tzinfo=None) if self.expires_at.tzinfo else self.expires_at
        return now > expires
    
    def days_left(self):
        """Сколько дней осталось до истечения"""
        if self.is_expired():
            return 0
        now = datetime.now().replace(tzinfo=None)
        expires = self.expires_at.replace(tzinfo=None) if self.expires_at.tzinfo else self.expires_at
        delta = expires - now
        return delta.days

class Payment(Base):
    __tablename__ = 'payments'
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'))
    amount = Column(Float)
    currency = Column(String)
    payment_system = Column(String)
    payment_id = Column(String, unique=True)
    status = Column(String, default='pending')
    created_at = Column(DateTime, default=lambda: datetime.now(moscow_tz).replace(tzinfo=None))
    paid_at = Column(DateTime, nullable=True)
    plan_months = Column(Integer)
    
    user = relationship("User", back_populates="payments")

class SupportTicket(Base):
    __tablename__ = 'support_tickets'
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'))
    message = Column(Text)
    admin_reply = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(moscow_tz).replace(tzinfo=None))
    replied_at = Column(DateTime, nullable=True)
    is_resolved = Column(Boolean, default=False)
    
    user = relationship("User", back_populates="support_tickets")

class Settings(Base):
    __tablename__ = 'settings'
    
    id = Column(Integer, primary_key=True)
    free_trial_hours = Column(Integer, default=48)
    free_trial_enabled = Column(Boolean, default=True)
    welcome_message = Column(Text, default="Добро пожаловать!")

# Создание таблиц
def init_db():
    try:
        Base.metadata.create_all(bind=engine)
        print("✅ База данных успешно инициализирована!")
        
        db = SessionLocal()
        settings = db.query(Settings).first()
        if not settings:
            settings = Settings()
            db.add(settings)
            db.commit()
            print("✅ Настройки по умолчанию созданы!")
        
        db.close()
        
    except Exception as e:
        print(f"❌ Ошибка при инициализации базы данных: {e}")
        raise e

if __name__ == "__main__":
    init_db()
