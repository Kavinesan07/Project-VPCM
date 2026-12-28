# VPCM — Vendor Onboarding & Procurement Compliance (Phase 1 Core)

Full-stack Phase 1 procurement compliance portal covering **Vendor Onboarding & Verification**, **Requirements & Sealed Bidding**, **Weighted Scoring & Purchase Recommendation**, **Tiered Approvals**, **Immutable Purchase Order Issuance**, and **Audit Logging**.

## Tech Stack

- **Backend:** FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, MSSQL (`pyodbc` + ODBC Driver 18 for SQL Server), JWT (`pwdlib`), optional Cloudinary storage (`backend/requirements.txt`)
- **Frontend:** React 19, React Router, Vite 8, Bootstrap 5, Bootstrap Icons
- **Verified Runtimes (local):** Python 3.14.8, Node.js v22.14.0


## version

 Python 3.14.8
 node v22.14.0
 npm 10.9.2
 fastapi  0.165.2
 react@16.3
 react-dom@19.3.1
 react-router-dom@7.18.7
 mssql 22.9.2
 bootstrap 5
 html standard 
 vscode 1.150.0
 
 
## Repository Layout

```text
Project-VPCM/
├── backend/
│   ├── alembic/              # Database migrations
│   ├── app/
│   │   ├── core/             # Config, security, jurisdiction helpers, Cloudinary
│   │   ├── dbmodel/          # SQLAlchemy models, enums, session setup
│   │   ├── routes/           # FastAPI route handlers (auth, vendors, requirements, ...)
│   │   ├── schemas/          # Pydantic request/response schemas
│   │   ├── services/         # Business rules, scoring, approval, PO & audit services
│   │   └── seed.py           # Idempotent demo data seeder
│   ├── tests/                # Pytest integration suite (VPCM_TEST)
│   ├── .env.example          # Environment variable template
│   └── requirements.txt
├── frontend/
│   ├── public/favicon.svg    # Owl brand favicon
│   ├── src/
│   │   ├── components/       # BrandLogo, Footer, Sidebar, ProtectedRoute, StatusBadge
│   │   ├── context/          # AuthContext / useAuth
│   │   ├── data/             # Role navigation config
│   │   └── pages/            # Login, Register, Dashboard, Vendor & Procurement screens
│   └── package.json
├── docs/
│   ├── state-diagrams.md
│   ├── permission-matrix.md
│   └── validation-and-scoring.md
└── .github/workflows/ci.yml
```

## Quick Start (Windows / MSSQL)

### 1. Environment Configuration

Copy `backend/.env.example` to `backend/.env` and set your MSSQL credentials and `SECRET_KEY` (and optional `CLOUDINARY_*` keys):

```powershell
Copy-Item backend\.env.example backend\.env
```

Ensure Microsoft SQL Server and **ODBC Driver 18 for SQL Server** are installed, and create the `VPCM` and `VPCM_TEST` databases (or let `app.seed` initialize them).

### 2. Backend Setup, Migration & Seed

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Apply Alembic schema migrations to VPCM
.\venv\Scripts\alembic.exe upgrade head

# Seed sample data (defaults to --target test -> VPCM_TEST; pass --target main for VPCM)
.\venv\Scripts\python.exe -m app.seed --target test
# .\venv\Scripts\python.exe -m app.seed --target main

# Start FastAPI server (http://127.0.0.1:8000)
.\venv\Scripts\uvicorn.exe main:app --reload
```

### 3. Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## Demo Credentials (`seed.py`)

All seeded accounts share the demo password **`Password123!`**:

| Role | Email | Notes |
| --- | --- | --- |
| Admin | `admin@gmail.com` | Internal user, category & audit log management |
| Verification Officer | `verifier1@gmail.com` | `verifier2@gmail.com` also seeded |
| Procurement Officer | `procurement1@gmail.com` | `procurement2@gmail.com` also seeded |
| Approver (50k) | `approver50k@gmail.com` | Approval limit `50,000.00` |
| Approver (250k) | `approver250k@gmail.com` | Approval limit `250,000.00` |
| Approver (1M) | `approver1m@gmail.com` | Approval limit `1,000,000.00` |
| Approved Vendors | `vendor1@gmail.com`, `vendor2@gmail.com`, `vendor3@gmail.com` | Ready for invitations & sealed bidding |
| Draft Vendor | `vendor.draft@gmail.com` | Incomplete onboarding profile |
| Inactive User | `inactive@gmail.com` | Deactivated staff account |

## Verification Commands

```powershell
# Backend tests & HTML coverage report (runs against TEST_DATABASE_URL / VPCM_TEST, writes backend/htmlcov/index.html)
cd backend
.\venv\Scripts\pytest.exe -v

# Frontend lint and production build
cd frontend
npm run lint
npm run build
```

> **Note:** Running `pytest` resets and tests against `TEST_DATABASE_URL` (`VPCM_TEST`). Re-run `python -m app.seed --target test` afterward if you also want seeded sample records present in `VPCM_TEST`.

## Documentation & Phase 2 Operations

- [State Diagrams & Workflow Rules](docs/state-diagrams.md)
- [Role, Permission & Separation-of-Duty Matrix](docs/permission-matrix.md)
- [Validation, Scoring & Compliance Rules](docs/validation-and-scoring.md)
- [API Versioning Policy](docs/api-versioning.md) & [OpenAPI v1 Snapshot](docs/openapi-v1.json)
- [Security Checklist](docs/security-checklist.md) & [Encryption Key Rotation Guide](docs/encryption-key-rotation.md)
- [Changelog](CHANGELOG.md)

### Daily Compliance Job

```powershell
# Run daily expiry & 24h quotation deadline check manually
cd backend
.\venv\Scripts\python.exe -m app.jobs.compliance_check
```
