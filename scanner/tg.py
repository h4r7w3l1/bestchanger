import logging
import requests

from scanner.config import telegram


def notify(message):
    creds = telegram()
    if not creds:
        return
    token, chat_id = creds
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": message},
            timeout=5,
        )
        if not resp.ok:
            logging.warning(f"Telegram notify failed: {resp.status_code} {resp.text}")
    except Exception as e:
        logging.warning(f"Telegram notify error: {type(e).__name__}")
