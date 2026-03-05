#!/bin/bash

# Цвета для вывода
GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${GREEN}Установка VPN бота...${NC}"

# Проверка прав root
if [ "$EUID" -ne 0 ]; then 
  echo -e "${RED}Пожалуйста, запустите с root правами (sudo)${NC}"
  exit 1
fi

# Обновление системы
echo -e "${GREEN}Обновление системы...${NC}"
apt update && apt upgrade -y

# Установка зависимостей
echo -e "${GREEN}Установка зависимостей...${NC}"
apt install -y python3 python3-pip python3-venv git postgresql postgresql-contrib

# Установка Xray
echo -e "${GREEN}Установка Xray...${NC}"
bash -c "$(curl -L https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install

# Создание пользователя и базы данных PostgreSQL
echo -e "${GREEN}Настройка PostgreSQL...${NC}"
sudo -u postgres psql <<EOF
CREATE USER vpn_bot_user WITH PASSWORD 'Ren1205198806022006';
CREATE DATABASE vpn_bot_db OWNER vpn_bot_user;
GRANT ALL PRIVILEGES ON DATABASE vpn_bot_db TO vpn_bot_user;
EOF

# Клонирование репозитория
echo -e "${GREEN}Клонирование бота...${NC}"
cd /root
git clone https://github.com/ТВОЙ_АККАУНТ/vpn-bot.git vpn_bot
cd vpn_bot

# Создание виртуального окружения
echo -e "${GREEN}Создание виртуального окружения...${NC}"
python3 -m venv venv
source venv/bin/activate

# Установка зависимостей
echo -e "${GREEN}Установка Python зависимостей...${NC}"
pip install aiogram==2.25.1 pytz python-dotenv sqlalchemy asyncpg psycopg2-binary

# Создание файла .env
echo -e "${GREEN}Создание файла .env...${NC}"
cat > .env <<EOF
BOT_TOKEN=8465303463:AAEuGBUAd-qK_y3agpcb9OeJYb6QNwAHrYM
ADMIN_ID=1684751552
GROUP_ID=-1003839964720
CRYPTOBOT_TOKEN=540507:AAyXFAZkerRA5kUrrlOmNHs1mV4xZuBZKeO

DB_HOST=localhost
DB_PORT=5432
DB_NAME=vpn_bot_db
DB_USER=vpn_bot_user
DB_PASSWORD=Ren1205198806022006

# ЮKassa (заполнить позже)
YKASSA_SHOP_ID=
YKASSA_SECRET_KEY=

# Настройки сервера
SERVER_IP=$(curl -s ifconfig.me)
XRAY_PORT=443
EOF

# Инициализация базы данных
echo -e "${GREEN}Инициализация базы данных...${NC}"
python3 database.py

# Настройка systemd сервиса
echo -e "${GREEN}Настройка systemd сервиса...${NC}"
cat > /etc/systemd/system/vpn-bot.service <<EOF
[Unit]
Description=VPN Bot Service
After=network.target postgresql.service

[Service]
Type=simple
User=root
WorkingDirectory=/root/vpn_bot
Environment="PATH=/root/vpn_bot/venv/bin"
ExecStart=/root/vpn_bot/venv/bin/python /root/vpn_bot/bot.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

# Настройка мониторинга
cat > /etc/systemd/system/vpn-monitor.service <<EOF
[Unit]
Description=VPN Monitor Service
After=network.target vpn-bot.service

[Service]
Type=simple
User=root
WorkingDirectory=/root/vpn_bot
ExecStart=/root/vpn_bot/venv/bin/python /root/vpn_bot/monitor.py
Restart=always
RestartSec=60

[Install]
WantedBy=multi-user.target
EOF

# Создание базовой конфигурации Xray
cat > /usr/local/etc/xray/config.json <<EOF
{
  "log": {
    "loglevel": "warning"
  },
  "inbounds": [
    {
      "port": 443,
      "protocol": "vless",
      "settings": {
        "clients": [],
        "decryption": "none"
      },
      "streamSettings": {
        "network": "tcp",
        "security": "none",
        "tcpSettings": {
          "header": {
            "type": "http",
            "request": {
              "version": "1.1",
              "method": "GET",
              "path": ["/"],
              "headers": {
                "Host": ["www.google.com"],
                "User-Agent": [
                  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ],
                "Accept-Encoding": ["gzip, deflate"],
                "Connection": ["keep-alive"]
              }
            },
            "response": {
              "version": "1.1",
              "status": "200",
              "reason": "OK",
              "headers": {
                "Content-Type": ["application/octet-stream"],
                "Transfer-Encoding": ["chunked"],
                "Connection": ["keep-alive"]
              }
            }
          }
        }
      }
    }
  ],
  "outbounds": [
    {
      "protocol": "freedom",
      "tag": "direct"
    }
  ]
}
EOF

# Запуск сервисов
echo -e "${GREEN}Запуск сервисов...${NC}"
systemctl daemon-reload
systemctl enable vpn-bot
systemctl start vpn-bot
systemctl enable vpn-monitor
systemctl start vpn-monitor
systemctl restart xray

echo -e "${GREEN}✅ Установка завершена!${NC}"
echo -e "${GREEN}Проверьте статус бота: systemctl status vpn-bot${NC}"
