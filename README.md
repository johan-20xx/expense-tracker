# ExpenseIQ

A small Flask + MySQL personal-finance app: expenses, income, monthly budgets,
savings goals, CSV export and recurring expenses. It uses raw, parameterized
SQL through `flask-mysqldb` (no ORM) and is deployed on Railway.

## Requirements

- Python 3.12
- MySQL 8 or compatible
- `pip` (a virtual environment is recommended)

## Local setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows: .venv\Scripts\activate
# or: source .venv/bin/activate  # macOS / Linux
python -m pip install -r requirements.txt
```

## Database

`schema.sql` is the **authoritative** schema. The database is created from
scratch from it — there is no migration path and existing data is disposable.
Create an empty database, then import the schema:

```bash
mysql -u "$MYSQLUSER" -p"$MYSQLPASSWORD" -h "$MYSQLHOST" \
      -P "${MYSQLPORT:-3306}" "$MYSQLDATABASE" < schema.sql
```

On Windows PowerShell, pipe the file in explicitly if redirection is awkward:

```powershell
Get-Content schema.sql -Raw | mysql -u $env:MYSQLUSER -p$env:MYSQLPASSWORD -h $env:MYSQLHOST -P $env:MYSQLPORT $env:MYSQLDATABASE
```

## Configuration

All deployment settings come from environment variables (Railway injects these
automatically):

| Variable | Purpose | Default for local dev |
| --- | --- | --- |
| `MYSQLHOST` | MySQL host | `localhost` |
| `MYSQLUSER` | MySQL user | `root` |
| `MYSQLPASSWORD` | MySQL password | `your_local_password` |
| `MYSQLDATABASE` | Database name | `expense_tracker` |
| `MYSQLPORT` | MySQL port | `3306` |
| `PORT` | HTTP port for the app / gunicorn | `5000` (`app.py` only) |
| `SECRET_KEY` | Flask session-signing secret | *unset — see below* |
| `SESSION_COOKIE_SECURE` | Send the session cookie only over HTTPS | `false` |

### `SECRET_KEY` is optional — but you should set it

The app **prefers** `SECRET_KEY` from the environment. If it is absent, the app
generates a random key at startup and prints a loud warning to stderr. That
keeps the app bootable (so a fresh Railway deploy cannot fail on a missing
secret), but it means:

- **Every restart invalidates all sessions** — users are logged out.
- **Each worker has a different key**, so sessions do not survive a redirect to
  another worker.

Set `SECRET_KEY` to a long, stable random value as soon as you can, especially
before exposing the app publicly:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## Running

Development:

```bash
python app.py
```

Production (the `Procfile` used by Railway):

```
web: gunicorn "app:create_app()" --bind 0.0.0.0:$PORT --workers 1
```

The factory is invoked by gunicorn through the string above; `PORT` is supplied
by the platform.

## Tests

The suite needs **no MySQL server** — route tests inject a fake DB into the app
factory:

```bash
python -m pytest -q
```

CI (`.github/workflows/ci.yml`) runs the same command on Python 3.12 for every
push and pull request.

## Free hosting (Render + TiDB Cloud)

Railway's trial has expired, so the same app can be hosted for **$0** using two
free services. Neither asks for a credit card.

### 1. Free MySQL-compatible database (TiDB Cloud Starter)

1. Sign up at https://tidbcloud.com and create a **Starter** cluster with
   **MySQL-compatible** compatibility mode.
2. Set a root password and note the connection details shown by the **Connect**
   button: host, port `4000`, user (looks like `xxxx.root`) and database name.
3. Create the tables by running the contents of `schema.sql` in the cluster's
   SQL editor (or with a MySQL client). Without this step the site will show
   database errors.

Free quota: 5 GiB storage and 50 million request units per month per instance.
If you exceed it, new connections are refused until the next month.

### 2. Free website (Render)

1. Sign up at https://render.com and choose **New → Blueprint**.
2. Connect your GitHub account and select `johan-20xx/expense-tracker`.
   Render detects `render.yaml` and creates the web service automatically.
3. In the new service, open **Environment** and fill in:
   `MYSQLHOST`, `MYSQLUSER`, `MYSQLPASSWORD` and `MYSQLDATABASE` using the
   TiDB details from step 1. `MYSQLPORT` is already `4000`, and `SECRET_KEY`
   is generated for you by the Blueprint.
4. Wait for the first deploy to finish, then open the `onrender.com` URL shown
   at the top of the service page. That is your site.

A free Render web service sleeps after 15 minutes without visitors, so the
first visit after a quiet period takes about a minute to wake up. This is
normal, not a failure.

The app now uses the pure-Python `PyMySQL` driver when available, so Render
does not need native MySQL libraries installed. It also reconnects
automatically when the database closes an idle connection.

## Known limitations

- **Rate limiting uses an in-memory store.** The default Flask-Limiter backend
  is per-process, so two or more gunicorn workers would each keep their own
  counters and the effective limit would be multiplied by the worker count. The
  `Procfile` therefore pins `--workers 1`. Moving to multiple workers requires a
  shared storage backend (for example Redis via `RATELIMIT_STORAGE_URI`). The
  limit itself is unchanged: 10 credential submissions per minute per client on
  `/login` and `/register`; page loads (`GET`) are not counted.
- **No schema migrations.** The database is recreated from `schema.sql`; changes
  to it require reimporting and losing existing data.
- **Rate-limit keys by IP when anonymous and by user id when logged in.**
  Railway's `ProxyFix` is applied so the forwarded client IP is used rather than
  the proxy's address.
