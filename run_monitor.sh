#!/bin/bash
cd /root/vpn_bot
source venv/bin/activate
while true; do
    python monitor.py
    sleep 60
done
