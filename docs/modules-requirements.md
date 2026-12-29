
PYTHON PROJECT REQUIREMENTS - MODULE EXPLANATIONS
================================================

1. DATABASE & ORM
-----------------
alembic          - Manages database migrations and schema changes.
SQLAlchemy       - Connects Python applications with databases using ORM.
pyodbc           - Connects Python to SQL Server and ODBC databases.

2. FASTAPI & SERVER
-------------------
fastapi          - Builds fast REST APIs using Python.
starlette        - Handles HTTP requests, responses, and middleware.
uvicorn          - Runs the FastAPI application server.
h11              - Handles HTTP/1.1 communication.
httptools        - Provides fast HTTP parsing.
websockets       - Supports real-time WebSocket communication.
watchfiles       - Detects file changes during development.
anyio            - Supports asynchronous programming.
click            - Creates command-line commands.

3. DATA VALIDATION & CONFIGURATION
----------------------------------
pydantic         - Validates request and response data.
pydantic_core    - Provides the core validation engine for Pydantic.
pydantic-settings - Manages application settings and environment variables.
annotated-types  - Provides reusable type constraints.
annotated-doc    - Adds documentation metadata to annotated types.
typing-inspection - Inspects Python type annotations.
typing_extensions - Provides additional typing features.
python-dotenv    - Loads environment variables from .env files.
PyYAML           - Reads and writes YAML files.

4. AUTHENTICATION & SECURITY
----------------------------
bcrypt           - Hashes passwords securely.
passlib          - Provides password hashing and verification.
pwdlib           - Provides password hashing utilities.
python-jose      - Creates and verifies JWT tokens.
cryptography     - Provides encryption and decryption tools.
ecdsa            - Supports digital signatures.
rsa              - Supports RSA encryption and signatures.
pyasn1           - Handles ASN.1 data encoding and decoding.
cffi             - Connects Python with C libraries.
pycparser        - Parses C language code.
six              - Helps maintain Python version compatibility.

5. EMAIL & FILE UPLOAD
----------------------
email-validator  - Validates email addresses.
python-multipart - Handles form data and file uploads.
cloudinary       - Uploads and manages images and files.
dnspython        - Performs DNS lookups and supports email validation.

6. HTTP & NETWORK COMMUNICATION
-------------------------------
httpx            - Sends HTTP requests to external APIs.
httpcore         - Handles low-level HTTP connections for HTTPX.
certifi          - Provides trusted SSL certificates.
idna             - Handles international domain names.

7. RATE LIMITING & MONITORING
-----------------------------
slowapi          - Limits API requests to prevent abuse.
limits           - Provides rate-limiting functionality.
deprecated       - Marks old functions or features as deprecated.

8. TESTING & CODE QUALITY
-------------------------
pytest           - Tests Python application code.
pytest-cov       - Measures test code coverage.
coverage         - Tracks executed lines of code during tests.
ruff             - Checks code errors and formatting issues.
pluggy           - Provides a plugin and hook system.
iniconfig        - Reads INI configuration files.
packaging        - Handles Python package versions and dependencies.
Pygments         - Highlights programming code syntax.
colorama         - Adds colored text to terminal output.
wrapt            - Helps create decorators and function wrappers.


================================================
IMPORTANT COMMAND-LINE NOTES
================================================

1. Install all requirements:
pip install -r requirements.txt

2. Check installed packages:
pip list

3. Check a specific package:
pip show fastapi

4. Run FastAPI project:
uvicorn main:app --reload

5. Run tests:
pytest

6. Run tests with coverage:
pytest --cov=app

7. Check code quality:
ruff check .

8. Fix Ruff issues automatically:
ruff check . --fix

9. Create Alembic migration:
alembic revision --autogenerate -m "create tables"

10. Apply database migrations:
alembic upgrade head

11. Generate requirements file:
pip freeze > requirements.txt

12. Create virtual environment:
python -m venv venv

13. Activate virtual environment (Windows):
venv\Scripts\activate

14. Deactivate virtual environment:
deactivate


================================================
IMPORTANT PROJECT MODULES
================================================

FastAPI          - API Development
Pydantic         - Data Validation
SQLAlchemy       - Database Operations
Alembic          - Database Migrations
Uvicorn          - Server Running
Passlib / pwdlib - Password Hashing
Python-JOSE      - JWT Authentication
Cloudinary       - Image Storage
SlowAPI          - Rate Limiting
Pytest           - Testing
Ruff             - Code Quality
Python-Dotenv    - Environment Configuration

================================================
END OF NOTES
================================================
