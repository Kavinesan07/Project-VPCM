from sqlalchemy import text
import uvicorn

from app import app
from app.database import engine
from app.dbmodel import models 

def check_db_connection() -> None:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        print("Database connection check: SUCCESS")
    except Exception as exc:
        print(f"Database connection check: FAILED ({exc})")


if __name__ == "__main__":
    check_db_connection()
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)

