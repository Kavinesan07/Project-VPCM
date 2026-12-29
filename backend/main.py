import uvicorn
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import app  # noqa: F401 - ASGI entry point for uvicorn
from app.database import engine
from app.dbmodel import models  # noqa: F401 - register models


def check_db_connection() -> None:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        print("Database connection check: SUCCESS")
    except (SQLAlchemyError, OSError) as exc:
        print(f"Database connection check: FAILED ({exc})")


if __name__ == "__main__":
    check_db_connection()
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
