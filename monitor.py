#!/usr/bin/env python3
import os
import json
import time
import subprocess
from datetime import datetime
import asyncpg
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = f"postgresql://{os.getenv('DB_USER')}:{os.getenv('DB_PASSWORD')}@{os.getenv('DB_HOST')}:{os.getenv('DB_PORT')}/{os.getenv('DB_NAME')}"

def get_xray_logs():
    try:
        result = subprocess.run(
            ['journalctl', '-u', 'xray', '--since', '1 minute ago', '--output=json'],
            capture_output=True,
            text=True
        )
        return result.stdout.splitlines()
    except:
        return []

def parse_connection_from_log(log_line):
    try:
        log = json.loads(log_line)
        message = log.get('MESSAGE', '')
        
        import re
        uuid_pattern = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
        uuids = re.findall(uuid_pattern, message)
        
        if uuids and 'tunnel' in message.lower():
            return {
                'uuid': uuids[0],
                'ip': re.search(r'\d+\.\d+\.\d+\.\d+', message).group() if re.search(r'\d+\.\d+\.\d+\.\d+', message) else None,
                'time': log.get('__REALTIME_TIMESTAMP', datetime.now().isoformat())
            }
    except:
        pass
    return None

async def check_connections():
    conn = await asyncpg.connect(DATABASE_URL)
    
    keys = await conn.fetch("""
        SELECT id, key_uuid, user_id, device_id FROM vpn_keys 
        WHERE is_active = true AND expires_at > NOW()
    """)
    
    connections = {}
    
    logs = get_xray_logs()
    for log_line in logs:
        conn_info = parse_connection_from_log(log_line)
        if conn_info and conn_info['uuid']:
            uuid = conn_info['uuid']
            ip = conn_info['ip']
            
            if uuid not in connections:
                connections[uuid] = set()
            if ip:
                connections[uuid].add(ip)
    
    for key in keys:
        uuid = key['key_uuid']
        if uuid in connections and len(connections[uuid]) > 1:
            print(f"Блокировка ключа {uuid}: обнаружено подключение с {len(connections[uuid])} разных IP")
            
            await conn.execute("""
                UPDATE vpn_keys SET is_active = false 
                WHERE id = $1
            """, key['id'])
            
    await conn.close()

if __name__ == "__main__":
    import asyncio
    asyncio.run(check_connections())
