# NeuroSQL - Setup Guide

## Prerequisites
- Python 3.10+
- pip
- A Google Gemini API key
- MySQL or PostgreSQL database (to connect to)

## Installation

### 1. Clone the repository
```bash
git clone https://gitlab.com/smartgrow-infotech-group2/c2.git
cd c2
```

### 2. Set up the backend
```bash
cd backend
python -m venv venv

# Windows
venv\Scripts\activate

# macOS/Linux
source venv/bin/activate

pip install -r requirements.txt
```

### 3. Configure environment variables
```bash
cp .env.example .env
```
Edit `.env` and fill in:
```
SECRET_KEY=any-random-secret-string
GEMINI_API_KEY=your-google-gemini-api-key
```

### 4. Run the application
```bash
python run.py
```

Open your browser at: **http://localhost:5000**

## Project Structure
```
c2/
├── backend/
│   ├── app/
│   │   ├── __init__.py          # Flask app factory
│   │   ├── models.py            # Database models
│   │   ├── routes/
│   │   │   ├── auth.py          # Login / Register
│   │   │   ├── dashboard.py     # Dashboard stats
│   │   │   ├── database.py      # Connections & schema
│   │   │   ├── query.py         # NL2SQL pipeline
│   │   │   ├── history.py       # Query history
│   │   │   └── export.py        # CSV/Excel/JSON/PDF
│   │   └── services/
│   │       ├── db_connector.py  # DB connection & execution
│   │       ├── schema_rag.py    # RAG-based schema retrieval
│   │       ├── llm_service.py   # Gemini multi-model integration
│   │       ├── export_service.py# Export logic
│   │       └── audit_service.py # Audit logging
│   ├── requirements.txt
│   ├── .env.example
│   └── run.py
└── frontend/
    ├── templates/
    │   ├── base.html
    │   ├── layout/sidebar.html
    │   ├── auth/
    │   │   ├── login.html
    │   │   └── register.html
    │   ├── dashboard/index.html
    │   ├── query/index.html
    │   ├── database/
    │   │   ├── connections.html
    │   │   └── schema_explorer.html
    │   └── history/index.html
    └── static/
```

## Features Implemented
| # | Feature | Status |
|---|---------|--------|
| 1 | Dynamic Database Connection (MySQL/PostgreSQL) | ✅ |
| 2 | Automatic Schema Discovery | ✅ |
| 3 | Schema Explorer UI | ✅ |
| 4 | Natural Language Querying | ✅ |
| 5 | RAG-Based Schema Retrieval (TF-IDF in-memory) | ✅ |
| 6 | Multi-LLM Integration (Gemini Flash/Pro) | ✅ |
| 7 | SQL Validation & Self-Correction | ✅ |
| 8 | Query Optimization | ✅ |
| 9 | Controlled DB Operations (with confirmation) | ✅ |
| 10 | Query Execution & Result Table | ✅ |
| 11 | Data Visualization (Chart.js) | ✅ |
| 12 | SQL Explanation | ✅ |
| 13 | Query History & Conversation Context | ✅ |
| 14 | Security, Auth & Audit Logging | ✅ |
| 15 | Export (CSV, Excel, JSON, PDF) | ✅ |
