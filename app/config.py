from dataclasses import dataclass
import os


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    slack_signing_secret: str = os.getenv("SLACK_SIGNING_SECRET", "")
    slack_bot_token: str = os.getenv("SLACK_BOT_TOKEN", "")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    summary_default_limit: int = _env_int("SUMMARY_DEFAULT_LIMIT", 25)
    summary_max_messages: int = _env_int("SUMMARY_MAX_MESSAGES", 50)
    summary_max_chars: int = _env_int("SUMMARY_MAX_CHARS", 12000)
    cron_secret: str = os.getenv("CRON_SECRET", "")
    database_url: str = os.getenv("DATABASE_URL", "")
    summaries_table: str = os.getenv("SUMMARIES_TABLE", "summary_logs")
    app_name: str = os.getenv("APP_NAME", "Slack Thread Summarizer")


settings = Settings()
