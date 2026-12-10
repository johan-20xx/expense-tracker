# ExpenseIQ hardening & completion — design

Date: 2026-12-08
Status: proposed

## Intent and why

`johan-20xx/expense-tracker` is a working Flask/MySQL personal finance app built in March 2026. It has good instincts (parameterized SQL, bcrypt, per-user scoping) but critical security gaps and several unfinished/incorrect behaviours. The goal is to make it safe to expose publicly, correct in its numbers, maintainable, and complete — without changing what the app is or how it is deployed.

## Goals

1. Close the P0 security gaps: hardcoded session secret, absent CSRF protection, missing session hardening, absent login throttling.
2. Fix incorrect dashboard aggregation when a category filter is active.
3. Add server-side validation for all user input and safe CSV export.
4. Restructure the monolith into Flask blueprints with a small, shared DB layer — without changing the database engine (still MySQL via `flask-mysqldb`).
5. Finish the unfinished features: recurring expenses actually generate entries, income can be edited, long lists are paginated.
6. Make the repo self-contained and deployable: `schema.sql`, correct `requirements.txt`, README, gunicorn Procfile, CI.
7. Add automated tests covering security helpers, validation, dashboard math, and route-level ownership.

## Non-goals

- No change to the product concept, visual design, or currency/theme features.
- No migration to SQLAlchemy/Postgres/frontend framework.
- No new features beyond the three explicitly requested completions (recurring, income edit, pagination).
- No changes to the live deployment configuration on Railway except the Procfile/requirements names needed for correctness.

## Anti-goals (what would make this a failure)

- A "fix" that breaks the existing Railway deploy.
- A refactor that changes user-visible behaviour or loses data.
- Security theatre: adding a CSRF library without actually applying tokens to every state-changing route.

## Constraints

- Existing DB schema is inferred from SQL in `app.py`; no `.sql` file exists. The new `schema.sql` must be reconstructible from the current queries and must not require destructive migration of existing data.
- Deploy target is Railway with env vars `MYSQLHOST`, `MYSQLUSER`, `MYSQLPASSWORD`, `MYSQLDATABASE`, `MYSQLPORT`, `PORT`.
- Python/Flask version is unpinned; the new `requirements.txt` will pin compatible ranges.
- Tests must run on a developer machine without a MySQL server (unit tests for pure logic; integration tests use a fake DB double injected into the app factory).

## Approaches considered

### A. Surgical patch only
Fix the P0/P1 items inside the existing `app.py`. Smallest diff, fastest, but leaves the 330-line monolith and the unfinished features — explicitly rejected by the user.

### B. Blueprint restructure + hardened DB layer + feature completion (chosen)
Split into blueprints (`auth`, `expenses`, `income`, `budgets`, `goals`, `profile`, `export`) plus `extensions.py`, `db.py`, `utils.py`, `config.py`, and an app factory in `app.py`. Keep raw parameterized SQL against MySQL via a small shared helper. Add the fixes and the three completed features. Trades moderate file churn for a maintainable result that still deploys the same way.

### C. Full ORM rewrite
SQLAlchemy models + Flask-Migrate + service layer. Cleanest long-term architecture, but a large rewrite of every query, a migration story for existing data, and a much bigger regression surface than this project needs. Rejected.

## Decisions (builder's calls, not user decisions)

- **DB access:** keep `flask-mysqldb` and raw parameterized SQL, centralised in `db.py` with `query()`, `execute()`, and `commit()` helpers. No ORM.
- **CSRF:** Flask-WTF `CSRFProtect` with hidden tokens on every POST form; all state-changing routes become POST-only (delete, logout). A 400 error handler gives a clear message on token failure.
- **Rate limiting:** Flask-Limiter on `/login` and `/register` (e.g. 10 per minute per IP), returning the existing templates with an error rather than a raw 429.
- **Session config:** secret from `SECRET_KEY` env var when set; otherwise a random per-start key with a loud warning (see Resolutions); `SESSION_COOKIE_HTTPONLY=True`, `SESSION_COOKIE_SAMESITE="Lax"`, `SESSION_COOKIE_SECURE` from env, `PERMANENT_SESSION_LIFETIME` 12 hours, session cleared and regenerated on login.
- **Dashboard math:** compute one unfiltered period summary (totals, category breakdown, budget, insights) and a separate filtered expense list. Stat cards, charts and insights always use the unfiltered summary; the table shows the filtered rows with its own "showing" total. Label the filter clearly.
- **Recurring expenses:** add a `recurring_rules` table (title, amount, category, notes, location, who_paid, start_date, user_id, active). On each dashboard/expense load, materialize occurrences from `start_date` through the current month for active rules, skipping duplicates via a unique `(rule_id, occurrence_month)` key in a `recurring_occurrences` table. Deleting a generated expense removes the occurrence row; it does not delete the rule. Add a page to manage (pause/delete) rules.
- **Income edit:** add `/income/edit/<int:id>` GET/POST scoped by `user_id`.
- **Pagination:** `?page=N` with a shared `PAGE_SIZE` (20) on expense table and income list, with prev/next links and total count.
- **Validation:** small `validators.py` helpers — `parse_amount` (Decimal > 0, 2dp), `parse_date` (ISO), `bounded_int` for month/year, `clean_text` with max lengths. Errors are re-rendered into the same template with an `error` message instead of a 500.
- **CSV:** prefix cells beginning with `= + - @` (after whitespace) with a single quote.
- **Testing:** pure functions get unit tests; route tests use an app factory with a fake DB injected. No MySQL needed in CI.
- **Dependencies:** `requirements.txt` (correct spelling), pinned ranges; add Flask-WTF, Flask-Limiter, pytest.
- **CI:** `.github/workflows/ci.yml` runs `pytest` on push/PR.

## Implementation order (for the plan)

1. Skeleton: factory, config, extensions, db, validators, templates moved unchanged.
2. Security: secret/session config, CSRF, rate limit, POST-only mutations.
3. Correctness: dashboard aggregation, input validation, CSV escaping.
4. Features: recurring rules + occurrences, income edit, pagination.
5. Repo hygiene: schema.sql, README, Procfile, requirements, CI.
6. Tests written before each corresponding change (TDD), run after each step.

## Resolutions to the builder check

User decisions:
- **SECRET_KEY:** the user cannot confirm adding an env var on Railway yet. The app will still *prefer* `SECRET_KEY` from the environment, but if it is absent it will generate a random key at startup, print a prominent warning, and continue. Consequence: sessions reset on restart and across workers. The README will state this and recommend setting `SECRET_KEY` when possible. Fail-fast is therefore **not** used.
- **Live schema:** the user chose to recreate the MySQL database from scratch. `schema.sql` becomes the authoritative full definition (all tables, including the new recurring tables). Existing data is disposable; no destructive migration path is needed.

Builder calls (recorded here so they can be checked while reading):
- **New tables:** `schema.sql` includes `recurring_rules`, `recurring_occurrences` (unique `(rule_id, occurrence_month)`), and `occurrence_skips` for tombstones. A documented `mysql -e "source schema.sql"` step is the rollout; no migration framework.
- **Existing `is_recurring=1` rows:** left as standalone historical expenses. They are **not** backfilled into rules — backfilling would double-count the current month. New recurring rules are created only from the Add Expense checkbox going forward.
- **Deletion of a generated occurrence:** records a skip in `occurrence_skips`, so the month stays deleted and is not regenerated on the next load.
- **Add form recurring checkbox:** creates a rule **and** its first occurrence in the same transaction. Recurrence day is the original day-of-month, clamped to the last valid day for short months (e.g. 31 → 28/29 in February).
- **Runtime:** pin CI to Python 3.12 (the final `runtime.txt` in git history was `python-3.12.0`).
- **Rate limiting:** use `ProxyFix` so Railway's forwarded IP is honoured; throttle by IP for anonymous routes and by `user_id` where authenticated. Procfile uses one gunicorn worker so the in-memory limiter store is consistent; document that multiple workers would need a shared store.
- **Column lengths:** since the DB is being recreated, `schema.sql` defines sensible types (`VARCHAR(255)` for short text, `TEXT` for notes, `DECIMAL(12,2)` for amounts, `DATE` for dates) and validators enforce the same limits in the app.

## What is left to the builder

Exact file layout, test doubles, commit granularity, and the wording of user-facing error messages are implementation details. Any decision that would change the product behaviour or deploy story must come back for approval.
