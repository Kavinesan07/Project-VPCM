from decimal import Decimal

from pydantic_settings import BaseSettings, SettingsConfigDict


# ------------------------ Core (Application & env settings (DB, JWT, Cloudinary, CORS)) || Used by: core/config.py:settings (all modules)
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str
    TEST_DATABASE_URL: str = (
        "mssql+pyodbc://sa:0203@KAVI/VPCM_TEST"
        "?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=no&TrustServerCertificate=yes"
    )
    SECRET_KEY: str
    FIELD_ENCRYPTION_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    COOKIE_SECURE: bool = False
    APP_CURRENCY: str = "USD"
    APPROVAL_SINGLE_LIMIT: Decimal = Decimal("100000.00")
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,https://localhost"
    UPLOAD_DIR: str = "uploads"
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""
    CLOUDINARY_FOLDER: str = "vpcm_documents"
    DB_ECHO: bool = False

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def cloudinary_enabled(self) -> bool:
        return bool(
            self.CLOUDINARY_CLOUD_NAME.strip()
            and self.CLOUDINARY_API_KEY.strip()
            and self.CLOUDINARY_API_SECRET.strip()
        )


settings = Settings()
