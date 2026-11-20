# NeuroSQL: How it works and how to run it

NeuroSQL is a Flask web app that lets you ask questions about a database in plain English.
It writes the SQL with Google Gemini, checks and optimizes it, runs it on your database,
and shows the answer as a table and a chart.

- [1. Run it](#1-run-it)
- [2. First steps in the app](#2-first-steps-in-the-app)
- [3. Connect your own MySQL database](#3-connect-your-own-mysql-database)
- [4. How it works](#4-how-it-works)
- [5. The pages](#5-the-pages)
- [6. Project structure](#6-project-structure)
- [7. Configuration](#7-configuration)
- [8. Troubleshooting](#8-troubleshooting)
- [9. Running it for other people](#9-running-it-for-other-people)

---

## 1. Run it

### What you need

| Requirement | Notes |
|---|---|
| Python 3.11 | The project is tested on 3.11.9. |
| A Google Gemini API key *(optional)* | Free from [Google AI Studio](https://aistudio.google.com/app/apikey). Without it, switch on **[Demo mode](#demo-mode-no-api-key)** on the Query page. |
| Internet access in the browser | Fonts, Chart.js, GSAP, Lenis, Motion and Three.js load from CDNs. |
| MySQL or PostgreSQL *(optional)* | Only if you want to query your own database. A sample SQLite store is built in. |

### Step 1: Create a virtual environment and install packages

Run these from the `backend` folder. Always use a virtual environment, because the packages pin
specific versions (for example `numpy 1.26`) that can clash with other projects.

**Windows (PowerShell)**
```powershell
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

**macOS / Linux**
```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Step 2: Create `backend/.env`

Copy the example file and fill it in:

```powershell
copy .env.example .env        # Windows
cp .env.example .env          # macOS / Linux
```

```ini
SECRET_KEY=paste-a-long-random-string-here
GEMINI_API_KEY=your-gemini-api-key
FLASK_ENV=development
```

Generate a good `SECRET_KEY` with:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

> **Set `SECRET_KEY` once, before you add any database connections, and keep it.**
> It signs your login session **and** is the key that encrypts saved database passwords.
> If you change it later, existing connections can no longer be decrypted and you'll have to
> re-enter their passwords. If you leave it unset, the app falls back to a public default
> (`dev-secret-key`), which is not safe beyond your own machine.

### Step 3: Start the server

```powershell
python run.py
```

Open **http://localhost:5000**. The landing page appears. Click **Get started** to create an account.

The server runs in debug mode, so it reloads automatically when you edit Python files or
templates. After changing templates, refresh the browser with **Ctrl + F5**.

---

## 2. First steps in the app

1. **Create an account** on the Register page. Every new account automatically gets a
   **Sample Store (SQLite)** connection with four tables (`customers`, `orders`, `order_items`,
   `products`), and it's set as the active connection, so you can start immediately.
2. Open **Schema Explorer** to browse the tables. Switch to **3D graph** to see them as an
   interactive 3D model with their foreign-key links.
3. Open **Query** and ask something like *"Revenue by product category"*. Press **Run query**
   or **Ctrl + Enter**.
4. Look at the generated SQL, the plain-English explanation, the results table and the chart.
   Export with **CSV / Excel / JSON / PDF**.
5. Everything you ask is saved in **History**. Star a query there to keep it in **Bookmarks**.

### Demo mode (no API key)

Click **Demo mode** (the switch next to the model picker on the Query page) to try the app without
a Gemini key. It stays off until you turn it on, and your choice is remembered in the browser.
Click it again to go back to AI.

- While it's on, the Query page shows a *"Demo mode is on"* notice, and the model picker reads
  **Demo engine (offline)**.
- If Demo mode is off and no `GEMINI_API_KEY` is set, asking a question shows an error that
  points you to the key or to Demo mode.
- Questions are turned into SQL by a built-in rule engine (`app/services/demo_engine.py`), not by
  AI. The SQL **runs for real** on your database, and results, charts, exports and History all work
  as normal.
- It understands:
  - common Sample Store questions, such as *Top 5 customers by total order value*,
    *Revenue by product category*, *Average order value by country*, *Products running low on stock*,
    *Best-selling products*, *Orders each month* and *Total revenue*;
  - simple patterns on **any** database: *Show 10 rows from X*, *How many X are there?*,
    *X by column*, *Top 5 X by column*, *Cheapest 3 X by column*,
    *Average / total / max / min column of X*.
- It is **read-only**. Requests to delete, update or create things get a clear message instead of a
  query.
- Questions it can't map to a table get suggestions for ones it can answer, instead of a guess.

If you had accounts from before the sample database existed, give them the demo connection with:

```powershell
python seed_demo.py
```

---

## 3. Connect your own MySQL database

NeuroSQL does not create databases. It connects to one that already exists.

1. **Make sure MySQL is running.** On Windows it's the `MySQL80` service, listening on port 3306.
2. **Create a database and a user** (for example in MySQL Workbench, logged in as `root`):

   ```sql
   CREATE DATABASE IF NOT EXISTS mydb;
   CREATE USER IF NOT EXISTS 'neurosql'@'%' IDENTIFIED BY 'choose-a-password';
   GRANT ALL PRIVILEGES ON mydb.* TO 'neurosql'@'%';
   FLUSH PRIVILEGES;
   ```

   The `'%'` host lets the user log in whether the app connects through `127.0.0.1` or `localhost`.
   To only read data, grant `SELECT` instead of `ALL PRIVILEGES`.

3. In NeuroSQL go to **Connections → Add connection → MySQL** and enter:

   | Field | Example |
   |---|---|
   | Connection name | `Local MySQL` |
   | Host | `127.0.0.1` |
   | Port | `3306` |
   | Database name | `mydb` |
   | Username | `neurosql` |
   | Password | the password from step 2 |

4. Click **Test connection** first, then **Save & connect**. The app checks the credentials before
   saving anything. A wrong password or database name shows MySQL's own error message.

A connection in MySQL Workbench is only a shortcut stored in Workbench. NeuroSQL keeps its own
list, so add the connection here as well. PostgreSQL works the same way (default port 5432).
SQLite only needs the path to a `.db` file.

---

## 4. How it works

### The big picture

```
 Browser (Jinja pages + JS)                Flask backend                        Outside
┌──────────────────────────┐   JSON    ┌──────────────────────────┐
│ Dashboard · Query ·      │ ────────▶ │ Blueprints (app/routes)  │
│ Schema Explorer · …      │ ◀──────── │   auth, query, database, │
└──────────────────────────┘           │   history, export, …     │
                                       │            │             │
                                       │ Services (app/services)  │   prompts   ┌──────────────┐
                                       │   llm_service ───────────┼───────────▶ │ Google Gemini│
                                       │   schema_rag  (TF-IDF)   │             └──────────────┘
                                       │   sql_safety             │   SQL       ┌──────────────┐
                                       │   db_connector ──────────┼───────────▶ │ Your database│
                                       │   crypto_service         │             │ MySQL / PG / │
                                       │   export_service         │             │ SQLite       │
                                       └────────────┬─────────────┘             └──────────────┘
                                                    │ SQLAlchemy
                                       ┌────────────▼─────────────┐
                                       │ instance/neurosql.db     │  users, connections,
                                       │ (the app's own database) │  history, settings, audit log
                                       └──────────────────────────┘
```

NeuroSQL uses **two kinds of database**:

- **Its own database** (`backend/instance/neurosql.db`, SQLite) stores users, saved connections,
  query history, saved queries, bookmarks, tags, shares, settings and the audit log.
- **Your databases** are the ones you connect on the Connections page. NeuroSQL reads their
  schema and runs the generated SQL against them.

### What happens when you ask a question

All of this happens in `POST /api/query` (`app/routes/query.py`):

1. **Checks.** The question must not be empty, and you need a connection you're allowed to use
   (your own or one shared with you). If **Demo mode** is switched on, the question goes to the
   [demo engine](#demo-mode-no-api-key) instead, and the steps below don't apply. If it's off and
   no `GEMINI_API_KEY` is set, you get an error explaining both options.
2. **Find the relevant schema (RAG).** When you connect a database, its schema is split into one
   text chunk per table and indexed with TF-IDF (`schema_rag.py`). For each question, only the top
   5 most similar tables are sent to the AI. This keeps prompts small for large databases.
   The index lives in memory and is rebuilt automatically after a server restart.
3. **Generate SQL.** Gemini receives the question, the relevant schema, the database type (MySQL /
   PostgreSQL / SQLite) and your last few questions, so follow-ups like *"now only for Italy"*
   work. The model is the one picked on the Query page, or your default from **Settings**.
4. **Validate and self-correct.** A second Gemini call checks the SQL against the schema and dialect
   and fixes problems before anything runs.
5. **Safety gate** (`sql_safety.py`).
   - `DROP DATABASE`, `DROP SCHEMA` and `GRANT ALL` are always **blocked**.
   - Anything that changes data or structure (`INSERT`, `UPDATE`, `DELETE`, `CREATE`, `ALTER`,
     `DROP`, …) **stops and asks you to confirm** in a dialog before it runs.
   - Plain reads (`SELECT`, `WITH`, `EXPLAIN`, …) continue straight away.
6. **Optimize** (read queries only, if *Auto-optimize* is on in Settings). Gemini rewrites the SQL
   for performance. Write queries are never rewritten, so what runs is exactly what you confirmed.
7. **Execute.** The SQL runs on your database through SQLAlchemy. Results are capped at
   5,000 rows.
   - If the optimized version fails, the validated original is tried instead.
   - If that also fails, the database's own error message goes back to Gemini **once** for a
     correction, and the fixed query is re-run. The page tells you when this happened.
8. **Explain.** Gemini writes a short plain-English summary and step list of what the query does.
9. **Record.** The question, SQL, status, row count and timing go into your **History**. The
   action is written to the **audit log**.
10. **Show.** The page displays the SQL (generated and optimized), the explanation, a searchable,
    paginated table, a chart and export buttons.

### Security details

| Topic | How it's handled |
|---|---|
| Passwords (your account) | Hashed with bcrypt, never stored in plain text. |
| Database passwords | Encrypted with Fernet (AES) using a key derived from `SECRET_KEY`. They are never sent back to the browser. |
| Sessions | Flask-Login cookies signed with `SECRET_KEY`. |
| Data sent to the AI | Only schema (table and column names, types, keys) and your question. Row data never goes to Gemini. |
| Dangerous SQL | Blocked or held for confirmation (see step 5 above). |
| Page rendering | Values from the database are HTML-escaped before display. |
| Audit trail | Connects, deletes, queries and sign-ins are logged with time and IP address. |

---

## 5. The pages

| Page | URL | What it's for |
|---|---|---|
| Landing | `/` | Public product page with the 3D hero, live demo and product tour. Signed-in users see **Open dashboard**. |
| Register / Sign in | `/register`, `/login` | Create an account or sign in. |
| Dashboard | `/dashboard` | Totals, success rate, average run time, 14-day activity chart, recent queries and account activity. |
| Query | `/query` | Ask questions. Pick the connection and model, see SQL, explanation, results, chart and exports. |
| Connections | `/connections` | Add, test, activate, explore and delete database connections. The **active** one is the default everywhere. |
| Schema Explorer | `/schema-explorer` | Browse tables, columns, keys and foreign keys, and preview 10 rows. **List** or **3D graph** view. **Query this table** jumps to the Query page with a question filled in. |
| Shared | `/shared-connections` | Share a connection with another user (read-only or read & write) and see what's shared with you. |
| History | `/history` | Every question you've asked. Search, filter by status, open details, **Run again**, delete, or star into Bookmarks. |
| Saved Queries | `/saved-queries` | Your reusable queries, optionally public to all users. **Use in query** sends one to the Query page. |
| Bookmarks | `/bookmarks` | History items you've starred. |
| Settings | `/settings` | Default model, auto-optimize, default chart type, rows per page, show SQL by default, and theme. |

Light and dark themes are available everywhere (sidebar → **Dark mode / Light mode**). On
phones, the sidebar becomes a menu button.

---

## 6. Project structure

```
c2-main/
├── GUIDE.md                  ← this file
├── README.md                 ← project overview / feature list
├── SETUP.md                  ← original setup notes
├── backend/
│   ├── run.py                ← starts the dev server on port 5000
│   ├── seed_demo.py          ← gives existing accounts the sample connection
│   ├── requirements.txt
│   ├── .env.example          ← copy to .env
│   ├── instance/
│   │   ├── neurosql.db       ← the app's own database (created on first run)
│   │   └── sample_store.db   ← the bundled demo database
│   └── app/
│       ├── __init__.py       ← create_app(): config, extensions, blueprints
│       ├── models.py         ← User, DatabaseConnection, QueryHistory, SavedQuery,
│       │                        QueryBookmark, QueryTag, SharedConnection,
│       │                        UserSettings, AuditLog
│       ├── routes/           ← one blueprint per area (pages + JSON APIs)
│       │   auth · dashboard · query · database · history · saved_queries
│       │   bookmarks · tags · shared_connections · settings · export
│       └── services/
│           llm_service.py    ← Gemini: generate / validate / optimize / explain
│           schema_rag.py     ← TF-IDF schema index and retrieval
│           sql_safety.py     ← classify SQL, block / require confirmation
│           db_connector.py   ← connect, extract schema, preview, execute
│           crypto_service.py ← encrypt / decrypt stored DB passwords
│           export_service.py ← CSV, Excel, JSON, PDF
│           access_service.py ← which connections a user may use (own + shared)
│           audit_service.py  ← audit log writer
│           sample_data.py    ← builds the sample store and demo connection
└── frontend/
    ├── templates/            ← Jinja pages (base.html holds the design system)
    │   ├── base.html · landing.html · layout/sidebar.html
    │   ├── auth/ · dashboard/ · query/ · database/ · history/
    │   └── saved_queries/ · bookmarks/ · shared_connections/ · settings/
    └── static/
        ├── js/hero3d.js      ← Three.js scene on the landing page
        ├── js/schema3d.js    ← Three.js 3D schema graph
        └── media/            ← screenshots, tour video and GIF used on the landing page
```

---

## 7. Configuration

All settings are environment variables, read from `backend/.env`.

| Variable | Required | Default | What it does |
|---|---|---|---|
| `SECRET_KEY` | **Yes** (beyond local testing) | `dev-secret-key` | Signs sessions and encrypts saved DB passwords. Set once and keep it. |
| `GEMINI_API_KEY` | For AI querying | *(none)* | Google Gemini key. Without it, use **Demo mode** on the Query page (rule-based, read-only). |
| `DATABASE_URL` | No | `sqlite:///neurosql.db` | Where the app stores its **own** data. Any SQLAlchemy URL works. |
| `FLASK_ENV` | No | | `development` locally. |

Available models: `gemini-2.0-flash` (default, fast), `gemini-1.5-flash`, `gemini-1.5-pro`
(stronger reasoning for complex questions). Change the default in **Settings**.

---

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| **"GEMINI_API_KEY is not set" when asking a question** | Add the key to `backend/.env` and restart `python run.py`, or click **Demo mode** on the Query page to try the app without one. |
| **Demo mode says it "could not match that question"** | The offline engine only understands simple patterns. Rephrase using a table name (e.g. *"Show 10 rows from orders"*), or add a Gemini key. |
| **Connections list is empty** | Connections belong to one account. New accounts get the Sample Store. For your own database, see [section 3](#3-connect-your-own-mysql-database). |
| **MySQL "Access denied for user"** | Wrong password, or the user doesn't exist for that host. Create it with `'%'` as the host (see section 3). |
| **MySQL "Unknown database"** | The Database name must be an existing schema. Create it first. |
| **Saved connections suddenly fail after changing `SECRET_KEY`** | Their passwords were encrypted with the old key. Delete and re-add them (or restore the old key). |
| **Page looks unstyled or buttons do nothing** | The browser can't reach the CDNs (offline or blocked). Check your internet connection and hard-refresh with **Ctrl + F5**. |
| **3D graph says WebGL is not available** | Enable hardware acceleration in your browser settings. The List view works regardless. |
| **Port 5000 already in use** | Stop the other process, or change the port in `run.py`. |
| **`pip install` fails on numpy / scikit-learn** | You're probably outside the virtual environment or on a different Python. Activate `venv` and use Python 3.11. |
| **Changes to templates don't show** | Hard-refresh with **Ctrl + F5**. |

---

## 9. Running it for other people

`python run.py` starts Flask's **development server** in debug mode, listening on all network
interfaces. That's right for your own machine, but not for a server others can reach. Before
deploying:

1. Set a strong `SECRET_KEY` and keep `.env` out of version control.
2. Run with a production server and debug **off**, for example on Windows:

   ```powershell
   pip install waitress
   waitress-serve --host 0.0.0.0 --port 8000 --call app:create_app
   ```

   or on Linux:

   ```bash
   pip install gunicorn
   gunicorn -w 4 -b 0.0.0.0:8000 "app:create_app()"
   ```

3. Put it behind HTTPS (for example nginx or a cloud load balancer).
4. For many users, point `DATABASE_URL` at MySQL or PostgreSQL instead of SQLite.
5. Give NeuroSQL's database users only the privileges they need. A `SELECT`-only user makes
   accidental writes impossible, even with the confirmation step.
