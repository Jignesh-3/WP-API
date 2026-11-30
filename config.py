from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent / ".env"

class Settings(BaseSettings):
    DATABASE_URL: str
    META_API_VERSION: str = "v21.0"
    META_PHONE_NUMBER_ID: str
    META_ACCESS_TOKEN: str
    WHATSAPP_TEMPLATE_NAME: str = "new_campaign_alert"
    WHATSAPP_TEMPLATE_LANG: str = "en"

    MAX_CONCURRENT_REQUESTS: int = 25
    HTTP_TIMEOUT_SECONDS: float = 15.0
    MAX_RETRIES: int = 2
    INTERNAL_API_KEY: str = ""

    @property
    def meta_messages_url(self) -> str:
        return (
            f"https://graph.facebook.com/{self.META_API_VERSION}/"
            f"{self.META_PHONE_NUMBER_ID}/messages"
        )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )




@lru_cache
def get_settings() -> Settings:
    return Settings()