# 🏦 BestChanger

На данный момент определяем дополнительно платформы обменников и WAF и прочие метаданные. Использует асинхронную обработку с `httpx` и многопоточность с `concurrent.futures`. Сделано с возможностью пилежки дополнительных модулей.

## 📦 Установка и запуск

```bash
git clone https://github.com/your-repo.git

cd your-repo

.env заполнить

docker-compose up -d
```

## 🚀 Запуск на Vercel (Hobby) + Supabase

Вариант для serverless: один эндпоинт `api/run.py` (Python runtime, `maxDuration: 300`), пишет в Postgres от Supabase. Весь пайплайн укладывается в 5 минут за счёт time-budget (270 с) и resume — прогресс хранится в таблице `scan_state`, следующий вызов продолжает с места остановки.

1. В Supabase (SQL Editor) выполнить `init_pg.sql`.
2. В Vercel → Project → Settings → Environment Variables задать:
   - `DATABASE_URL` — connection string Supabase **pooler, session mode, порт 6543** (`sslmode=require`)
   - `API_URL`, `TELEGRAM_BOT_TOKEN`, `CHAT_ID`, `PROXY`, `CF_PROXY` (опционально)
   - `RUN_SECRET` — секрет для авторизации вызовов
   - `TIME_BUDGET` (опционально, по умолчанию 270)
3. Деплой: `vercel --prod` (или привязка репозитория в Vercel).
4. Запуск вручную:

```bash
curl -H "Authorization: Bearer $RUN_SECRET" \
  "https://<app>.vercel.app/api/run?stage=all"   # all | scan | waf | dns
```

Запуск по расписанию — внешним триггером (Vercel Cron на Hobby только 1 раз в день), например GitHub Actions или cron-job.org с тем же curl. ASN определяется через Team Cymru DNS (`origin.asn.cymru.com`), отдельная база GeoLite2 не нужна.
