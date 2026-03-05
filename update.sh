#!/bin/bash

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${YELLOW}Обновление бота из GitHub...${NC}"

# Переход в папку бота
cd /root/vpn_bot

# Сохраняем текущую версию .env
cp .env .env.backup

# Получаем обновления
git pull origin main

# Восстанавливаем .env
mv .env.backup .env

# Активируем виртуальное окружение и обновляем зависимости
source venv/bin/activate
pip install --upgrade -r requirements.txt 2>/dev/null || pip install aiogram==2.25.1 pytz python-dotenv sqlalchemy asyncpg psycopg2-binary

# Обновляем базу данных (если нужно)
python3 database.py

# Перезапускаем сервисы
systemctl restart vpn-bot
systemctl restart vpn-monitor

echo -e "${GREEN}✅ Бот обновлен и перезапущен!${NC}"
