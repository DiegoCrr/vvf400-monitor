from getpass import getpass
import requests
try:
    token = getpass('Token del tuo bot (non visibile): ').strip()
    r = requests.get(f'https://api.telegram.org/bot{token}/getUpdates', timeout=20)
    r.raise_for_status()
    for entry in r.json().get('result', []):
        chat = entry.get('message', {}).get('chat', {})
        if chat.get('type') == 'private': print('CHAT_ID:', chat['id'])
    print('Se non appare alcun ID, manda un nuovo messaggio al bot e riprova.')
except (requests.RequestException, ValueError):
    raise SystemExit('Errore Telegram: verifica token, connessione ed eventuale webhook.') from None
