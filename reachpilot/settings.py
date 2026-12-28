from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables with prefix REACHPILOT_ (or a .env file)."""

    model_config = SettingsConfigDict(env_prefix="REACHPILOT_", env_file=".env", extra="ignore")

    llm: str = "fake"  # fake | anthropic | openai | ollama
    embed: str = "hash"  # hash | openai | ollama
    db_url: str = "sqlite:///./reachpilot.db"
    demo: bool = False
    accounts: bool = True  # everybody registers and has searches of their own; without, whoever opens the app sees everything
    searches_at_once: int = 6  # over all users; the others wait their turn, see docs/eval.md
    register_open: bool = True  # 0: no new accounts, except with python -m reachpilot.users add
    linkedin_client_id: str = ""  # an app made at linkedin.com/developers, for "connect LinkedIn" in the settings
    linkedin_client_secret: str = ""
    data_dir: str = "./data/user"

    contact_email: str = ""  # used in the crawler User-Agent
    sender_name: str = ""

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embed_model: str = "text-embedding-3-small"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "gemma4:e4b"  # the best and fastest of five on a laptop with 8 GB of graphics memory, see docs/eval.md
    ollama_embed_model: str = "nomic-embed-text"
    ollama_match_model: str = "embeddinggemma"  # small and fast, for the quick search; ollama pull embeddinggemma
    quick: bool = True  # results in seconds, the language model improves the texts afterwards

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_sender: str = ""

    business: bool = False  # work for customers: only sources whose terms allow it, see docs/business.md
    places_db: str = "./data/places.db"  # all places of OpenStreetMap on this computer, see scripts/build_places.py

    fetch_delay_s: float = 1.0
    allowed_hosts: str = "localhost,127.0.0.1,testserver"  # names under which the app may be opened
    allow_network: bool = False  # answer other computers too. Only with accounts, and only behind https


@lru_cache
def get_settings() -> Settings:
    return Settings()
