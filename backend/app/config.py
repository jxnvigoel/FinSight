"""Settings. Everything is read from the .env file in the project root."""
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    data_dir: Path = ROOT / "data"
    max_upload_mb: int = 150
    # Browser addresses allowed to call this API. Set FRONTEND_ORIGINS in .env to the
    # hosted site, comma-separated. Localhost stays in the default for this laptop.
    frontend_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    # Host header the API itself answers on. Add the public API hostname when hosting.
    allowed_hosts: list[str] = ["localhost", "127.0.0.1", "testserver"]

    ai_enabled: bool = True
    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"
    gemini_rpm: int = 5
    gemini_rpd: int = 20            # Google's free tier gave 20 requests a day for this model in December 2026: failed ones count too
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_rpm: int = 10
    groq_rpd: int = 100
    groq_tpm: int = 8000            # Groq's free allowance of tokens a minute for this model
    # Groq's free tier allows about 8K tokens a minute, so bigger prompts must not go there.
    groq_max_input_tokens: int = 5500

    @field_validator("frontend_origins", "allowed_hosts", mode="before")
    @classmethod
    def _split_list(cls, value):
        """Accept a JSON list or a comma-separated string from the environment."""
        if isinstance(value, str) and not value.strip().startswith("["):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    ai_timeout_seconds: int = 120       # for a step that sends page pictures
    ai_text_timeout_seconds: int = 60   # for a text answer

    @property
    def uploads(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "finsight.db"


settings = Settings()
