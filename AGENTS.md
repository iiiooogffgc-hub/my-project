# my-project

## Cursor Cloud specific instructions

### What this repo is

The product is a **Telegram TON-purchase bot** written in Python. The `main`
branch is currently just a placeholder README — the actual application code
lives in the `ton_bot/` directory on the feature branch
`claude/complete-bot-task-T6knZ` (see that branch's `README.md` for the
product/usage guide). When doing real work, check out or branch from the branch
that contains `ton_bot/`.

### Services / processes

The bot is two long-running Python processes that share a SQLite DB
(`tonbot.db`) and a `queue.json` file:

- `ton_bot/main_bot.py` — the user-facing bot built on `python-telegram-bot`
  (>=20). Runs `run_polling()`, shows the reply keyboard (Купить TON / Профиль /
  Помощь), records payment requests, serves profile/admin stats, and refreshes
  the TON→RUB rate from CoinGecko every 3h.
- `ton_bot/userbot.py` — a Telethon **userbot** worker that logs in as a user
  account, talks to `@stars_mint_bot`, and matches successful payments back to
  requests.
- `systemd/*.service` + `deploy.sh` are for **production** deploy on a server
  under `/root/ton_bot/` — they are not needed for local development.

### Dependencies

Only two third-party packages: `python-telegram-bot>=20` and `telethon`
(both installed by the update script). Everything else (`sqlite3`, `asyncio`,
`urllib`) is stdlib. There is no lockfile/`requirements.txt`; `deploy.sh` is the
source of truth for the dependency list.

### Non-obvious gotchas

- **Hardcoded absolute paths.** `db.py` (`DB_PATH`), `main_bot.py`
  (`QUEUE_FILE`) and `userbot.py` (`SESSION`, `QUEUE_FILE`) all point at
  `/root/ton_bot/...`. For local testing, monkeypatch these at runtime instead
  of editing the source, e.g. `import db; db.DB_PATH = Path('/tmp/tonbot.db')`.
- **`main_bot.py` / `userbot.py` use `from db import ...` and
  `from auth import ...`** (flat imports), so run them with `ton_bot/` as the
  working directory / on `sys.path`.
- **Running the real bot needs live Telegram credentials.** The bot token and
  Telethon `api_id/api_hash` are committed in the code, but the userbot also
  needs an interactive phone-login `.session` file that cannot be created
  headlessly. To sanity-check Telegram connectivity without a session, call
  `Bot(TOKEN).get_me()`.
- The DB/business layer (`db.py`) and the pure formatting/keyboard helpers in
  `main_bot.py` are fully testable offline and are the easiest way to verify the
  environment.

### Verify the environment quickly

With `ton_bot/` on the path: import `db, auth, main_bot, userbot`, redirect
`db.DB_PATH` to a temp file, then run `db.init_db()` + `db.create_payment(...)` +
`db.get_admin_stats()`. `main_bot.fetch_ton_rate()` confirms outbound network.
