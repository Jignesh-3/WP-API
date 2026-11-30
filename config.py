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

    # --- New Instagram Comment-to-DM Settings ---
    INSTAGRAM_ACCESS_TOKEN: str = ""
    INSTAGRAM_VERIFY_TOKEN: str = "gyc_ig_webhook_secret_2026"
    INSTAGRAM_GRAPH_HOST: str = "https://graph.instagram.com"
    INSTAGRAM_DM_TEXT: str = (
        "Hey! Thanks for commenting. Here is the link to join GetYouCollab "
        "and explore active brand campaigns: https://getyoucollab.com"
    )
    INSTAGRAM_TRIGGER_KEYWORDS: str = ""  # Comma-separated e.g. "link,collab,apply" (leave empty to reply to ALL comments)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")




@lru_cache
def get_settings() -> Settings:
    return Settings()