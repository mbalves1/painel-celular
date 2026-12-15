#!/usr/bin/env bash
# Sobe o servidor do painel e abre a página no celular conectado por USB.
set -e
cd "$(dirname "$0")"
PORTA=$(python3 -c "import json;print(json.load(open('config.json')).get('porta',8765))" 2>/dev/null || echo 8765)

# ambiente Python com as bibliotecas da agenda (só na primeira vez)
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q icalendar recurring_ical_events
fi

# sobe o servidor, se ainda não estiver no ar
if ! curl -s -o /dev/null "http://localhost:$PORTA/api/stats"; then
  nohup .venv/bin/python server.py > servidor.log 2>&1 &
  sleep 1
fi
echo "Servidor: http://localhost:$PORTA"

# celular via USB: túnel da porta, tela sempre ligada enquanto carrega, abre o navegador
if command -v adb >/dev/null && adb get-state >/dev/null 2>&1; then
  adb reverse tcp:$PORTA tcp:$PORTA
  adb shell svc power stayon usb
  adb shell am start -a android.intent.action.VIEW -d "http://localhost:$PORTA" >/dev/null
  echo "Aberto no celular."
else
  IP=$(hostname -I | awk '{print $1}')
  echo "Celular não encontrado pelo adb. Pelo Wi-Fi, abra no celular: http://$IP:$PORTA"
fi
