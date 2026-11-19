from dotenv import load_dotenv
from pydantic_settings import BaseSettings

from app.core.enums import Environment, LogLevel

load_dotenv()


class Settings(BaseSettings):
    PROJECT_NAME: str = "USV Labs API"
    VERSION: str = "0.1.0"

    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:8000"]

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/postgres"

    JWT_SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # Lab opening hours are local wall-clock times in this zone
    TIMEZONE: str = "Europe/Bucharest"

    LOG_LEVEL: LogLevel = LogLevel.INFO
    ENVIRONMENT: Environment = Environment.DEVELOPMENT


settings = Settings()
