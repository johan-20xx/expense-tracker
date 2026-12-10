# ExpenseIQ hardening & completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make ExpenseIQ safe to expose, numerically correct, maintainable, and complete while keeping Flask, MySQL, and the existing UI.

**Architecture:** Replace the single `app.py` with an app factory plus focused blueprints, a shared parameterized-MySQL helper, pure validation/analytics helpers, and an injectable fake DB for tests. Security fixes (secret key fallback, hardened cookies, CSRF, rate limiting, POST-only mutations) and the three completed features (recurring, income edit, pagination) land in small tested commits.

**Tech Stack:** Python 3.12, Flask, flask-mysqldb, Flask-WTF (CSRFProtect), Flask-Limiter, bcrypt, Chart.js, pytest, gunicorn.

**Spec:** `docs/superpowers/specs/2026-12-08-expenseiq-hardening-design.md`

## Global Constraints

- Python 3.12 (final `runtime.txt` in git history was `python-3.12.0`).
- Keep MySQL via `flask-mysqldb`. No ORM. All SQL must be parameterized.
- Railway env vars: `MYSQLHOST`, `MYSQLUSER`, `MYSQLPASSWORD`, `MYSQLDATABASE`, `MYSQLPORT`, `PORT`.
- `SECRET_KEY` is optional: if absent generate a random key at startup and print a warning. Never fail startup; document that sessions reset on restart.
- Database is recreated from scratch: `schema.sql` is authoritative. No data migration needed.
- No new features beyond recurring expenses, income editing and pagination.
- All state-changing routes must be POST-only and CSRF-protected.
- CI target: `pytest` on Python 3.12.

## Review Focus

- Logged-out user requests any data route → redirect to `/login`, no DB query. Test: `test_auth_required_on_all_data_routes` (Task 3).
- User A requests `/edit/<B's id>` or `/delete_income/<B's id>` → no row touched, redirect without changes. Test: `test_cross_user_mutation_is_noop` (Task 4).
- Active category filter → stat cards, insights and charts use the unfiltered period total; table shows only filtered rows. Test: `test_filtered_table_unfiltered_summary` (Task 4).
- Malformed `amount`, `date`, `month`, `year` → re-render with an error message, never a 500. Test: `test_invalid_inputs_do_not_500` (Task 2 and Task 4).
- CSV cell beginning with `=` → leading apostrophe so spreadsheets treat it as text. Test: `test_csv_formula_escaping` (Task 2).

---

### Task 1: Factory, config, extensions and DB layer

**Files:**
- Create: `app.py` (replaces current monolith), `config.py`, `extensions.py`, `db.py`, `blueprints/__init__.py`, `tests/conftest.py`
- Delete: old route bodies from `app.py` (templates stay untouched in this task)

**Interfaces:**
- Produces: `create_app(config_object=Config, fake_db=None) -> Flask`; `Config` class with `SECRET_KEY`, MySQL settings, `SESSION_COOKIE_HTTPONLY`, `SESSION_COOKIE_SAMESITE`, `SESSION_COOKIE_SECURE`, `PERMANENT_SESSION_LIFETIME`, `WTF_CSRF_ENABLED`, `PAGE_SIZE=20`.
- Produces: `extensions.py` exposing `mysql`, `csrf` (`CSRFProtect()`), `limiter` (`Limiter(get_remote_address)`).
- Produces: `db.py` with `query(sql, params=()) -> list[tuple]`, `query_one(sql, params=()) -> tuple | None`, `execute(sql, params=()) -> int`; all go through `current_app.extensions.get("fake_db") or mysql.connection`.
- Produces: `tests/conftest.py` with `FakeDB` (records `calls`, queueable `results`, `commit_count`, `lastrowid`) and fixtures `app`, `client`, `fake_db`; test config disables CSRF and uses a fake DB.

- [ ] **Step 1: Write failing factory tests**

```python
def test_create_app_uses_fake_db(app):
    with app.app_context():
        assert db.query_one("SELECT 1") == (1,)

def test_missing_secret_key_generates_key_and_warns(capsys):
    app = create_app(config_object=Config)
    assert len(app.config["SECRET_KEY"]) >= 32
    assert "SECRET_KEY" in capsys.readouterr().err
```

- [ ] **Step 2: Run them** — `pytest tests/test_factory.py -v`; expected FAIL (modules missing).

- [ ] **Step 3: Implement config/extensions/db/factory** — `create_app` loads config, initializes `mysql`, `csrf`, `limiter`, installs `ProxyFix(x_for=1)`, stores `fake_db` in `app.extensions` when supplied, registers blueprints from `blueprints/__init__.py`, registers the `inject_settings` context processor and the CSRF error handler. Keep `/` → `/login` redirect in a small `core` blueprint.

- [ ] **Step 4: Run tests** — `pytest tests/test_factory.py -v`; expected PASS.

- [ ] **Step 5: Commit** — `git add app.py config.py extensions.py db.py blueprints tests && git commit -m "refactor: add app factory, config, extensions and db layer"`

---

### Task 2: Validation and analytics helpers

**Files:**
- Create: `validators.py`, `analytics.py`, `tests/test_validators.py`, `tests/test_analytics.py`

**Interfaces:**
- Produces: `parse_amount(raw) -> Decimal` (positive, ≤2dp, else `ValueError`), `parse_date(raw) -> date` (ISO YYYY-MM-DD), `bounded_int(raw, low, high) -> int`, `clean_text(raw, max_len=255, required=False) -> str`, `csv_cell(value) -> str`, `clamp_day(year, month, day) -> int`.
- Produces: `summarize(all_exp, income_total, budget, last_total, month, year, currency) -> dict` with keys `total`, `cat_labels`, `cat_values`, `trend_labels`, `trend_values`, `insights`, `savings`, `most_spent`, `over_budget`.
- Produces: `paginate(rows, page, page_size) -> tuple[list, dict]` where dict has `page`, `pages`, `has_prev`, `has_next`.

**Tests (write first, expect FAIL, then implement, expect PASS):**

```python
def test_parse_amount_rejects_garbage():
    with pytest.raises(ValueError):
        parse_amount("12.345")

def test_bounded_int_rejects_out_of_range():
    with pytest.raises(ValueError):
        bounded_int("99", 1, 12)

def test_csv_formula_escaping():
    assert csv_cell("=SUM(A1)") == "'=SUM(A1)"
    assert csv_cell("-1") == "'-1"

def test_clamp_day_handles_february():
    assert clamp_day(2026, 2, 31) == 28

def test_summarize_uses_all_expenses_not_filtered_rows():
    rows = [(1, 1, "a", 100, "Food", "2026-03-01", "", "", "", 0),
            (2, 1, "b", 50, "Travel", "2026-03-02", "", "", "", 0)]
    result = summarize(rows, 200, 120, 50, 3, 2026, "₹")
    assert result["total"] == 150
    assert result["savings"] == 50
    assert result["over_budget"] is True

def test_paginate_clamps_page():
    rows, info = paginate(list(range(45)), 99, 20)
    assert rows == [40, 41, 42, 43, 44]
    assert info["pages"] == 3
```

- [ ] **Step 1:** Write the tests above. **Step 2:** Run `pytest tests/test_validators.py tests/test_analytics.py -v`, expect FAIL. **Step 3:** Implement helpers (use `Decimal` for money, `calendar.monthrange` for clamping, `re.match(r"^[=+\-@]", value)` for CSV). **Step 4:** Run again, expect PASS. **Step 5:** Commit `feat: add validation and analytics helpers`.

---

### Task 3: Auth blueprint and security hardening

**Files:**
- Create: `blueprints/auth.py`, `blueprints/core.py`, `tests/test_auth_security.py`
- Modify: `templates/base.html`, `templates/login.html`, `templates/register.html`, `templates/profile.html`

**Interfaces:**
- Consumes: `db.query_one`, `db.execute`, `csrf`, `limiter`, `validators.clean_text`.
- Produces: `auth_bp` with `/register`, `/login`, `/logout` (POST), `/profile`; `core_bp` with `/` and a `login_required` decorator in `blueprints/__init__.py` that redirects to `/login`.

- [ ] **Step 1: Write failing tests**

```python
def test_csrf_token_required(app, client, fake_db):
    app.config["WTF_CSRF_ENABLED"] = True
    fake_db.results = [(1, "u", "e", "hash", "₹", "light")]
    r = client.post("/login", data={"email": "e", "password": "p"})
    assert r.status_code == 400

def test_auth_required_on_all_data_routes(client):
    for path in ["/dashboard", "/income", "/budget", "/goals", "/profile", "/export", "/recurring"]:
        assert client.get(path).status_code == 302

def test_login_regenerates_session(client, fake_db):
    fake_db.results = [(1, "u", "e", "hash", "₹", "light")]
    with client.session_transaction() as s:
        s["user_id"] = 999
    client.post("/login", data={"email": "e", "password": "p"})
    with client.session_transaction() as s:
        assert s["user_id"] == 1
```

- [ ] **Step 2:** Run `pytest tests/test_auth_security.py -v`, expect FAIL.
- [ ] **Step 3:** Implement: bcrypt register/login with validated email/username/password; `@limiter.limit("10 per minute")` on login and register using a key function that returns `session.get("user_id")` when logged in else `get_remote_address()` (ProxyFix from Task 1 supplies the real IP); `session.clear()` before setting `user_id`; profile update with validation; logout POST-only. Add `{{ csrf_token() }}` to every form in the four templates and convert logout links to POST forms. Register a `CSRFError` handler rendering a plain "Invalid or missing CSRF token" message with 400.
- [ ] **Step 4:** Run the test file, expect PASS. **Step 5:** Commit `feat: harden auth with CSRF, rate limiting and safe sessions`.

---

### Task 4: Expenses blueprint, dashboard fix and pagination

**Files:**
- Create: `blueprints/expenses.py`, `tests/test_expenses.py`
- Modify: `templates/dashboard.html`, `templates/add.html`, `templates/edit.html`, `templates/base.html`

**Interfaces:**
- Consumes: `db.query`, `db.query_one`, `db.execute`, `analytics.summarize`, `analytics.paginate`, `validators`, `recurring.materialize` (Task 7 — until then use a no-op stub in this task's imports).
- Produces: `expenses_bp` with `/dashboard`, `/add`, `/edit/<int:id>`, `/delete/<int:id>` (POST).

- [ ] **Step 1: Write failing tests**

```python
def test_cross_user_mutation_is_noop(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [(7, 1, "x", 10, "Food", "2026-03-01", "", "", "", 0)]
    client.post("/delete/7")
    sql, params = fake_db.calls[-1]
    assert "user_id=%s" in sql and params[-1] == 1

def test_filtered_table_unfiltered_summary(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    with client:
        r = client.get("/dashboard?month=3&year=2026&category=Food")
    assert b"Total Spent" in r.data
    # summary values come from the unfiltered query, table rows from the filtered one
    assert any("AND category=%s" in sql for sql, _ in fake_db.calls)
    assert any("AND category=%s" not in sql for sql, _ in fake_db.calls)

def test_invalid_inputs_do_not_500(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    assert client.get("/dashboard?month=99").status_code in (200, 302)
    assert client.post("/add", data={"title": "x", "amount": "abc", "date": "bad"}).status_code == 200
```

- [ ] **Step 2:** Run, expect FAIL. **Step 3:** Implement: one unfiltered period query for `summarize`, separate filtered query for the table, `bounded_int` on month/year with fallback to current, validated fields on add/edit, POST-only delete with `user_id` scoping, `paginate` on the table and prev/next links in `dashboard.html`. **Step 4:** Run, expect PASS. **Step 5:** Commit `feat: correct dashboard aggregation, validate expenses, paginate`.

---

### Task 5: Income blueprint with edit

**Files:**
- Create: `blueprints/income.py`, `tests/test_income.py`
- Modify: `templates/income.html`

**Interfaces:**
- Consumes: `db.query`, `db.query_one`, `db.execute`, `validators`, `analytics.paginate`.
- Produces: `income_bp` with `/income` (GET/POST), `/income/edit/<int:id>` (GET/POST), `/delete_income/<int:id>` (POST).

- [ ] **Step 1: Write failing tests**

```python
def test_income_edit_is_user_scoped(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [(4, 1, "salary", 100, "job", "2026-03-01")]
    assert client.get("/income/edit/4").status_code == 200
    client.post("/income/edit/4", data={"title": "x", "amount": "120", "source": "job", "date": "2026-03-01"})
    sql, params = fake_db.calls[-1]
    assert "user_id=%s" in sql and params[-1] == 1

def test_delete_income_requires_post(client):
    with client.session_transaction() as s:
        s["user_id"] = 1
    assert client.get("/delete_income/4").status_code == 405
```

- [ ] **Step 2:** Run, expect FAIL. **Step 3:** Implement routes with validation, ownership scoping, pagination on the list and an Edit button in the template. **Step 4:** Run, expect PASS. **Step 5:** Commit `feat: add income editing and pagination`.

---

### Task 6: Budgets, goals, profile and export blueprints

**Files:**
- Create: `blueprints/budgets.py`, `blueprints/goals.py`, `blueprints/profile.py`, `blueprints/export.py`, `tests/test_secondary.py`
- Modify: `templates/budget.html`, `templates/goals.html`, `templates/profile.html` (from Task 3), `blueprints/auth.py` (profile route moves here)

**Interfaces:**
- Consumes: `db.query`, `db.query_one`, `db.execute`, `validators`, `analytics.paginate`.
- Produces: budgets/goals/profile/export blueprints with all mutations POST + CSRF, and `csv_cell` applied to every exported row.

- [ ] **Step 1: Write failing tests**

```python
def test_export_escapes_formula_cells(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [("=HYPERLINK(\"x\")", 10, "Food", "2026-03-01", "", "", "")]
    r = client.get("/export")
    assert b"'=HYPERLINK" in r.data

def test_goal_update_is_user_scoped(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    client.post("/goals", data={"action": "update", "goal_id": "5", "saved": "10"})
    sql, params = fake_db.calls[-1]
    assert "user_id=%s" in sql and params[-1] == 1
```

- [ ] **Step 2:** Run, expect FAIL. **Step 3:** Move profile into `profile.py`, port budget/goals/export routes, add validation and ownership checks. **Step 4:** Run, expect PASS. **Step 5:** Commit `refactor: split budgets, goals, profile and export into blueprints`.

---

### Task 7: Recurring expenses

**Files:**
- Create: `blueprints/recurring.py`, `tests/test_recurring.py`
- Modify: `blueprints/expenses.py` (call `materialize` on dashboard/add), `templates/add.html`, `templates/dashboard.html`, `templates/base.html` (nav link)

**Interfaces:**
- Consumes: `db.query`, `db.execute`, `validators.clamp_day`.
- Produces: `recurring.materialize(user_id) -> None`; `occurrence_dates(start_date, through_month) -> list[date]`; `recurring_bp` with `/recurring`, `/recurring/pause/<int:id>` (POST), `/recurring/delete/<int:id>` (POST), `/recurring/skip/<int:id>` (POST) where id is an occurrence.

- [ ] **Step 1: Write failing tests**

```python
def test_occurrence_dates_clamp_short_months():
    dates = occurrence_dates(date(2026, 1, 31), date(2026, 3, 1))
    assert [d.day for d in dates] == [31, 28, 31]

def test_delete_occurrence_creates_skip(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    client.post("/recurring/skip/9", data={"month": 3, "year": 2026})
    assert any("occurrence_skips" in sql for sql, _ in fake_db.calls)

def test_add_recurring_creates_rule_and_first_occurrence(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    client.post("/add", data={"title": "Rent", "amount": "1000", "category": "Bills",
                               "date": "2026-03-05", "is_recurring": "on"})
    assert any("recurring_rules" in sql for sql, _ in fake_db.calls)
    assert any("recurring_occurrences" in sql for sql, _ in fake_db.calls)
```

- [ ] **Step 2:** Run, expect FAIL. **Step 3:** Implement: `materialize` inserts missing occurrences up to current month, skipping `(rule_id, month)` present in `occurrence_skips`; `skip` records a tombstone and deletes the expense row; add-form checkbox creates rule + first occurrence in one transaction; pause flips `active=0`; existing `is_recurring=1` rows are left untouched. Add the manage page and nav link. **Step 4:** Run, expect PASS. **Step 5:** Commit `feat: implement recurring expenses with skip tombstones`.

---

### Task 8: Schema, docs, dependencies and CI

**Files:**
- Create: `schema.sql`, `README.md`, `requirements.txt`, `.github/workflows/ci.yml`, `templates/recurring.html` (from Task 7)
- Delete: `requirement.txt`, old `Procfile` content

**Interfaces:**
- Consumes: table definitions implied by all blueprint SQL.
- Produces: authoritative `schema.sql` for `users`, `expenses`, `income`, `budgets`, `savings_goals`, `recurring_rules`, `recurring_occurrences`, `occurrence_skips`.

- [ ] **Step 1: Write the files**
  - `schema.sql`: `CREATE TABLE IF NOT EXISTS` for all 8 tables with `VARCHAR(255)` short text, `TEXT` notes, `DECIMAL(12,2)` amounts, `DATE` dates, unique keys on `users.email`, `(rule_id, occurrence_month)`, `(rule_id, month)`.
  - `requirements.txt`: pinned compatible ranges for Flask, flask-mysqldb, bcrypt, gunicorn, Flask-WTF, Flask-Limiter, pytest; keep Python 3.12.
  - `Procfile`: `web: gunicorn "app:create_app()" --bind 0.0.0.0:$PORT --workers 1`.
  - `README.md`: setup, schema import command, env vars (including optional `SECRET_KEY` and the warning about session resets), test command, known limitations (in-memory rate limit store with multiple workers).
  - `.github/workflows/ci.yml`: `actions/setup-python@v5` with `python-version: "3.12"`, install requirements, run `pytest -q`.
- [ ] **Step 2: Verify locally** — `python -m compileall -q . && pytest -q`; expected PASS with no syntax errors.
- [ ] **Step 3: Commit** — `git add -A && git commit -m "chore: add schema, README, pinned deps, gunicorn Procfile and CI"`.

---

### Task 9: Full verification and PR

- [ ] **Step 1:** Run `pytest -q` and `python -m compileall -q .`; both must pass.
- [ ] **Step 2:** Grep for state-changing GET routes — `grep -R "@.*route.*methods" blueprints` plus manual check that no `/delete`, `/delete_income`, `/logout`, `/recurring/(pause|delete|skip)` route allows GET.
- [ ] **Step 3:** Verify every template POST form contains `csrf_token()`.
- [ ] **Step 4:** Push the branch and open a PR with a summary of security fixes, feature completions, and the DB-recreation rollout step.
- [ ] **Step 5:** Commit any final fixes found in verification.
