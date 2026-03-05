import json
import uuid
import subprocess
import os
from datetime import datetime, timedelta

class XrayManager:
    def __init__(self, config_path='/usr/local/etc/xray/config.json'):
        self.config_path = config_path
        self.server_ip = os.getenv('SERVER_IP', '95.81.102.13')
        self.port = os.getenv('XRAY_PORT', '443')
    
    def _load_config(self):
        """Загрузка конфигурации Xray"""
        try:
            with open(self.config_path, 'r') as f:
                return json.load(f)
        except FileNotFoundError:
            # Если файла нет, создаем базовую конфигурацию
            return {
                "log": {
                    "loglevel": "warning"
                },
                "inbounds": [{
                    "port": int(self.port),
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
                }],
                "outbounds": [{
                    "protocol": "freedom",
                    "tag": "direct"
                }]
            }
    
    def _save_config(self, config):
        """Сохранение конфигурации Xray"""
        # Создаем резервную копию
        if os.path.exists(self.config_path):
            backup_path = self.config_path + '.backup'
            try:
                with open(self.config_path, 'r') as src:
                    with open(backup_path, 'w') as dst:
                        dst.write(src.read())
            except:
                pass
        
        with open(self.config_path, 'w') as f:
            json.dump(config, f, indent=2)
    
    def _restart_xray(self):
        """Перезапуск Xray для применения изменений"""
        try:
            # Используем полный путь к systemctl
            result = subprocess.run(['/usr/bin/systemctl', 'restart', 'xray'], 
                                   check=True, 
                                   capture_output=True,
                                   text=True)
            print("✅ Xray перезапущен")
            return True
        except subprocess.CalledProcessError as e:
            print(f"❌ Ошибка при перезапуске Xray: {e}")
            print(f"STDERR: {e.stderr}")
            return False
        except Exception as e:
            print(f"❌ Неизвестная ошибка: {e}")
            return False
    
    def generate_key(self, email=None):
        """Генерация нового VLESS ключа (без flow параметра)"""
        if not email:
            email = f"user_{uuid.uuid4().hex[:8]}"
        
        key_uuid = str(uuid.uuid4())
        
        # Загружаем конфиг
        config = self._load_config()
        
        # Находим inbound
        inbound = config['inbounds'][0]
        
        # Добавляем нового клиента (БЕЗ flow параметра)
        if 'clients' not in inbound['settings']:
            inbound['settings']['clients'] = []
        
        inbound['settings']['clients'].append({
            "id": key_uuid,
            "email": email
            # flow параметр удален для совместимости
        })
        
        # Сохраняем конфиг
        self._save_config(config)
        
        # Перезапускаем Xray
        self._restart_xray()
        
        # Формируем VLESS ссылку в правильном формате
        config_text = (
            f"vless://{key_uuid}@{self.server_ip}:{self.port}"
            f"?security=none"
            f"&type=tcp"
            f"&headerType=http"
            f"&host=www.google.com"
            f"#VPN-{uuid.uuid4().hex[:8].upper()}"
        )
        
        print(f"✅ Сгенерирован ключ для {email}")
        return key_uuid, config_text
    
    def remove_key(self, key_uuid):
        """Удаление ключа"""
        config = self._load_config()
        inbound = config['inbounds'][0]
        
        if 'clients' in inbound['settings']:
            # Находим и удаляем клиента
            clients_before = len(inbound['settings']['clients'])
            inbound['settings']['clients'] = [
                c for c in inbound['settings']['clients'] 
                if c['id'] != key_uuid
            ]
            clients_after = len(inbound['settings']['clients'])
            
            if clients_before > clients_after:
                self._save_config(config)
                try:
                    subprocess.run(['/usr/bin/systemctl', 'restart', 'xray'], 
                                 check=True, 
                                 capture_output=True)
                    print(f"✅ Ключ {key_uuid} удален")
                except Exception as e:
                    print(f"❌ Ошибка при перезапуске Xray после удаления: {e}")
                return True
        
        print(f"❌ Ключ {key_uuid} не найден")
        return False
    
    def get_all_keys(self):
        """Получение всех ключей"""
        config = self._load_config()
        inbound = config['inbounds'][0]
        return inbound['settings'].get('clients', [])
    
    def cleanup_expired_keys(self, db_session):
        """Очистка истекших ключей из Xray (но не из БД)"""
        config = self._load_config()
        inbound = config['inbounds'][0]
        
        if 'clients' in inbound['settings']:
            # Получаем активные ключи из БД
            from database import VPNKey
            active_keys = db_session.query(VPNKey).filter_by(is_active=True).all()
            active_uuids = [k.key_uuid for k in active_keys]
            
            # Оставляем только те, что есть в БД
            clients_before = len(inbound['settings']['clients'])
            inbound['settings']['clients'] = [
                c for c in inbound['settings']['clients']
                if c['id'] in active_uuids
            ]
            clients_after = len(inbound['settings']['clients'])
            
            if clients_before != clients_after:
                self._save_config(config)
                try:
                    subprocess.run(['/usr/bin/systemctl', 'restart', 'xray'], 
                                 check=True, 
                                 capture_output=True)
                    print(f"✅ Очищено {clients_before - clients_after} истекших ключей")
                except Exception as e:
                    print(f"❌ Ошибка при перезапуске Xray после очистки: {e}")
