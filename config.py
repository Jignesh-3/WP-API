from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent / ".env"


class Settings(BaseSettings):
    DATABASE_URL: str = ""
    TIDB_HOST: str = ""
    TIDB_USER: str = ""
    TIDB_PASSWORD: str = ""
    TIDB_DB: str = "test"

    META_API_VERSION: str = "v21.0"
    META_PHONE_NUMBER_ID: str
    META_ACCESS_TOKEN: str
    WHATSAPP_TEMPLATE_NAME: str = "new_campaign_alert"
    WHATSAPP_TEMPLATE_LANG: str = "en"

    MAX_CONCURRENT_REQUESTS: int = 25
    HTTP_TIMEOUT_SECONDS: float = 15.0
    MAX_RETRIES: int = 2
    INTERNAL_API_KEY: str = ""

    # --- Instagram Comment-to-DM Settings ---
    INSTAGRAM_ACCESS_TOKEN: str = ""
    INSTAGRAM_VERIFY_TOKEN: str = "gyc_ig_webhook_secret_2026"
    INSTAGRAM_GRAPH_HOST: str = "https://graph.instagram.com"
    INSTAGRAM_DM_TEXT: str = (
        "Hey! Thanks for commenting. Here is the link to join GetYouCollab "
        "and explore active brand campaigns: https://getyoucollab.com"
    )
    INSTAGRAM_TRIGGER_KEYWORDS: str = ""

    @property
    def meta_messages_url(self) -> str:
        return (
            f"https://graph.facebook.com/{self.META_API_VERSION}/"
            f"{self.META_PHONE_NUMBER_ID}/messages"
        )

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )
INTERNAL_API_KEY: str = ""
META_APP_SECRET: str = ""
INSTAGRAM_CTA_URL: str = "https://gyc-crm.onrender.com"

@lru_cache
def get_settings() -> Settings:
    return Settings()