-- ExpenseIQ authoritative MySQL schema.
--
-- The database is recreated from scratch, so this file is the single source of
-- truth for every table the application reads or writes.  There is no data
-- migration path: import it once on a fresh database with
--
--   mysql -u "$MYSQLUSER" -p"$MYSQLPASSWORD" -h "$MYSQLHOST" \
--       -P "${MYSQLPORT:-3306}" "$MYSQLDATABASE" < schema.sql
--
-- Conventions (mirrored by validators.py):
--   * short text   -> VARCHAR(255)
--   * free-form notes -> TEXT
--   * money        -> DECIMAL(12,2)
--   * dates/month markers -> DATE
--
-- Column order is load-bearing.  Several routes use ``SELECT *`` and read rows
-- by positional index (auth/profile, and the edit templates for expenses,
-- income, budgets and goals), so the columns below are declared in exactly the
-- order those consumers expect.  Do not reorder them.

CREATE TABLE IF NOT EXISTS `users` (
    `id`       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `username` VARCHAR(255) NOT NULL,
    `email`    VARCHAR(255) NOT NULL,
    `password` VARCHAR(255) NOT NULL,
    `currency` VARCHAR(255) NOT NULL DEFAULT '₹',
    `theme`    VARCHAR(255) NOT NULL DEFAULT 'light',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uq_users_email` (`email`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `expenses` (
    `id`          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `user_id`     INT UNSIGNED NOT NULL,
    `title`       VARCHAR(255) NOT NULL,
    `amount`      DECIMAL(12,2) NOT NULL,
    `category`    VARCHAR(255) NOT NULL,
    `date`        DATE NOT NULL,
    `notes`       TEXT,
    `location`    VARCHAR(255),
    `who_paid`    VARCHAR(255),
    `is_recurring` TINYINT(1) NOT NULL DEFAULT 0,
    PRIMARY KEY (`id`),
    KEY `ix_expenses_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `income` (
    `id`      INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `user_id` INT UNSIGNED NOT NULL,
    `title`   VARCHAR(255) NOT NULL,
    `amount`  DECIMAL(12,2) NOT NULL,
    `source`  VARCHAR(255),
    `date`    DATE NOT NULL,
    PRIMARY KEY (`id`),
    KEY `ix_income_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `budgets` (
    `id`          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `user_id`     INT UNSIGNED NOT NULL,
    `month`       SMALLINT UNSIGNED NOT NULL,
    `year`        SMALLINT UNSIGNED NOT NULL,
    `limit_amount` DECIMAL(12,2) NOT NULL,
    PRIMARY KEY (`id`),
    -- Task 6's upsert is probe-then-write, not atomic: the unique key is what
    -- actually prevents duplicate rows for one user/month/year.
    UNIQUE KEY `uq_budget_user_month_year` (`user_id`, `month`, `year`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `savings_goals` (
    `id`       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `user_id`  INT UNSIGNED NOT NULL,
    `title`    VARCHAR(255) NOT NULL,
    `target`   DECIMAL(12,2) NOT NULL,
    `saved`    DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    `deadline` DATE,
    PRIMARY KEY (`id`),
    KEY `ix_goals_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `recurring_rules` (
    `id`        INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `user_id`   INT UNSIGNED NOT NULL,
    `title`     VARCHAR(255) NOT NULL,
    `amount`    DECIMAL(12,2) NOT NULL,
    `category`  VARCHAR(255) NOT NULL,
    `notes`     TEXT,
    `location`  VARCHAR(255),
    `who_paid`  VARCHAR(255),
    `start_date` DATE NOT NULL,
    `active`    TINYINT(1) NOT NULL DEFAULT 1,
    PRIMARY KEY (`id`),
    KEY `ix_rules_user_active` (`user_id`, `active`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `recurring_occurrences` (
    `id`               INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `rule_id`          INT UNSIGNED NOT NULL,
    `occurrence_month` DATE NOT NULL,
    `expense_id`       INT UNSIGNED,
    PRIMARY KEY (`id`),
    -- materialize() is a check-then-insert on every page load; this key is the
    -- real guard against duplicate occurrences under concurrent requests.
    UNIQUE KEY `uq_occurrence_rule_month` (`rule_id`, `occurrence_month`),
    KEY `ix_occurrence_rule` (`rule_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `occurrence_skips` (
    `id`      INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `rule_id` INT UNSIGNED NOT NULL,
    `month`   DATE NOT NULL,
    PRIMARY KEY (`id`),
    -- A skip is a tombstone: materialize() must never revive a deleted month.
    UNIQUE KEY `uq_skip_rule_month` (`rule_id`, `month`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
