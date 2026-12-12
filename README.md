# 🏦 BestChanger

Сканер обменников BestChange: список, платформа и её версия, WAF, DNS и ASN. Один пакет `scanner` работает локально и как функция Vercel `api/run.py`, база — Postgres. Список снимаем через `requests` и пул `concurrent.futures`, WAF и CMS — асинхронно через `httpx`, DNS и ASN — через `dnspython`. Стадии отдельные, новые модули пилятся рядом с `scan`, `waf` и `dns`.

## 📦 Установка и запуск

```bash
git clone https://github.com/h4r7w3l1/bestchanger.git

cd bestchanger

python -c "import sys; raise SystemExit('Python 3.11 or newer is required' if sys.version_info < (3, 11) else 0)"

python -m pip install -r requirements.txt

python -m scanner env

docker compose up -d --wait

python -m scanner
```

Нужен Python 3.11 или новее: на этом держится `dnspython` 2.9 и образ `python:3.12`.

`python -m scanner env` приводит `.env` к контракту ниже: уже записанные секреты оставляет, старые имена выкидывает, пустые `DATABASE_URL` и `RUN_SECRET` заполняет сам. Значения в консоль не печатает.

`python -m scanner` сам накатывает `sql/schema.sql`, потом гоняет `scan`, `waf` и `dns` до конца списка. WAF и DNS смотрят только обменники с `active = 1`. Смена `active` с 1 на 0 попадает в `history_add` на стадии списка. Одна стадия: `python -m scanner scan`. Только схема: `python -m scanner migrate`. Та же команда migrate накатывает схему на Supabase, если в `.env` лежит его `DATABASE_URL`.

Локальный Postgres: пользователь, пароль и база `bestchanger`, порт `5432`.

Образ в `Dockerfile` собирает тот же код. Запуск: передать `--env-file .env` и `DATABASE_URL` с хостом базы, видимым из контейнера.

## 🔑 Переменные

| Переменная | Кто задаёт | Зачем |
| --- | --- | --- |
| `BESTCHANGE_API_KEY` | человек | ключ BestChange |
| `DATABASE_URL` | человек на Vercel, локально подставляется сама | Postgres. На Vercel — Supabase pooler, transaction mode, порт 6543, `sslmode=require` |
| `RUN_SECRET` | генерируется | Bearer-секрет для `GET /api/run` |
| `TELEGRAM_BOT_TOKEN`, `CHAT_ID` | необязательно, оба сразу | уведомления |
| `PROXY` | необязательно | прокси для редиректов BestChange |
| `CF_PROXY` | необязательно | прокси для проверок WAF/CMS |
| `RESCAN_HOURS` | необязательно, иначе 0 | не повторять WAF или DNS, если своя проверка свежее N часов |

Хост API (`https://bestchange.app`) и лимит HTTP-вызова (270 с) заданы в коде. Пустая необязательная переменная выключает функцию.

## 🧩 Модули

- **scan** — список с BestChange, реальный URL по редиректу, резерв, рейтинг и отзывы. Фиксированный набор бирж по id пропускаем.
- **waf** — WAF по сигнатурам и платформа: premiumexchanger, exchanger-cms, boxexchanger, iexexchanger, richexchanger, moneytop, exchanger-pro, niceexchanger, oneexchanger, xchange. Уверенное совпадение пишет имя, два слабых — `name (probable)`. Версия, где её удалось снять, ложится в `platform_version`.
- **dns** — записи домена и ASN через Team Cymru DNS. Отдельная база GeoIP не нужна.

Прогресс стадий лежит в `scan_state`. Следующий запуск продолжает с места остановки.

## ☁️ Vercel

В Project → Settings → Environment Variables задать `DATABASE_URL`, `BESTCHANGE_API_KEY` и `RUN_SECRET` (скопировать из локального `.env` или сгенерировать ещё раз через `python -m scanner env`). Необязательные переменные — по желанию.

Схему накатить один раз: `python -m scanner migrate` с Supabase URL в `.env`, либо выполнить `sql/schema.sql` в SQL Editor.

Деплой: `vercel --prod` или привязка репозитория. Вход задан в `pyproject.toml` как `api.run:handler`, лимит функции 300 секунд. Пакеты на Vercel ставятся из `pyproject.toml`; локально и в CI — из `requirements.txt`. Списки версий совпадают.

```bash
curl -H "Authorization: Bearer $RUN_SECRET" \
  "https://<app>.vercel.app/api/run?stage=all"
```

`stage`: `all`, `scan`, `waf`, `dns`. На Hobby cron Vercel доступен раз в день, поэтому расписание удобнее внешним триггером с тем же curl.
