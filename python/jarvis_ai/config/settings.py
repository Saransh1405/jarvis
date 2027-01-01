from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProviderName = Literal["stub", "openai", "anthropic", "gemini"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    python_api_host: str = "0.0.0.0"
    python_api_port: int = 8000

    # Active LLM vendor: stub | openai | anthropic | gemini
    llm_provider: LLMProviderName = "stub"
    # Model for the active provider (leave stub-model to use vendor defaults)
    llm_model: str = "stub-model"
    # Cheaper model for background task steps. Empty uses llm_model for every step.
    llm_small_model: str = ""
    # Optional OpenAI-compatible base URL (OpenRouter, xAI, custom proxy)
    llm_base_url: str = ""
    # Generic fallback key when vendor-specific key is not set
    llm_api_key: str = ""
    openai_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    llm_max_tokens: int = Field(default=8192, ge=1, le=200000)

    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    internal_api_token: str = ""
    feature_telegram: bool = True

    # Google Calendar + Gmail. Off until the client id, secret and encryption key are set.
    google_client_id: str = ""
    google_client_secret: str = ""
    # A page of the web app. Must match the redirect URI in Google Cloud exactly.
    google_redirect_uri: str = "http://localhost:5173/apps/google"
    # Reach Gmail and Calendar through Google's agent (MCP) servers, which Google requires from 1 February 2027. Turn on
    # only with a client made "for an AI-powered agent" (docs/Google_Setup.md). Everyone then connects again.
    google_agent_servers: bool = False
    # Google Drive, Docs, Sheets and Slides: bots work with files the user picks. Always through the agent servers. A client
    # of its own, in a Google Cloud project of its own. Off until both are set.
    google_files_client_id: str = ""
    google_files_client_secret: str = ""
    # Where the web app is. Connected apps such as GitHub send people back to <this>/apps/<app>. Their keys are in AppKeys below.
    web_app_url: str = "http://localhost:5173"

    # Encrypts saved Google and app access and users' own AI keys. Changing it makes them unreadable.
    token_encryption_key: str = ""

    # Encrypts saved logins and API keys (docs/Vault_Setup.md). Off without it. To change it, put the new one first and
    # keep the old one after a comma.
    vault_encryption_key: str = ""

    # Web search. Off until a provider is chosen: searxng (your own server) or serper (serper.dev).
    search_provider: Literal["", "searxng", "serper"] = ""
    searxng_url: str = ""
    serper_api_key: str = ""

    # A browser for bots to use websites. Off until a provider is chosen: steel (steel.dev), or
    # local for a Chrome on this machine started with --remote-debugging-port (development only).
    browser_provider: Literal["", "steel", "local"] = ""
    steel_api_key: str = ""
    browser_local_url: str = ""

    # Files people attach. Off until one is chosen: r2 (Cloudflare R2, docs/Files_Setup.md) or local, a
    # folder on this machine (development only).
    file_storage: Literal["", "r2", "local"] = ""
    r2_endpoint: str = ""  # https://<account id>.r2.cloudflarestorage.com
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    files_local_dir: str = "/tmp/jarvis-files"
    files_local_url: str = "http://localhost:8000"  # where the browser reaches this Python API

    # Making pictures. Off until a provider is chosen: gemini (docs/Images_Setup.md). Needs file_storage and GEMINI_API_KEY.
    image_provider: Literal["", "gemini"] = ""
    image_model: str = "gemini-nano-banana-3"

    # Listening to recordings, and making videos. Each is off until a provider is chosen: gemini (docs/Video_Setup.md).
    # Both need file_storage and GEMINI_API_KEY.
    recording_provider: Literal["", "gemini"] = ""
    transcribe_model: str = "gemini-transcribe-1"
    video_provider: Literal["", "gemini"] = ""
    video_model: str = "gemini-omni-1.2-flash"

    # Daily limits per plan (billing/plans.py). Turn off for a private server.
    plan_limits_enabled: bool = True
    # Daily counts restart at midnight here.
    plan_limits_timezone: str = "Asia/Kolkata"
    # Rupees per US dollar, for bots' daily spending limits. The web app reads the same variable.
    usd_inr: float = Field(default=88, gt=0, validation_alias=AliasChoices("USD_INR", "VITE_USD_INR"))
    # Paid plans. Off until the first five are set; the Max plan is sold once its own is set too. See docs/Payments_Setup.md.
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    razorpay_plan_own_key: str = ""
    razorpay_plan_pro: str = ""
    razorpay_plan_max: str = ""

    worker_poll_interval_seconds: int = Field(default=5, ge=1, le=60)
    worker_task_slots: int = Field(default=4, ge=1, le=20)  # tasks running at the same time
    worker_batch_size: int = Field(default=20, ge=1, le=100)
    job_lease_seconds: int = Field(default=60, ge=5, le=600)

    # Postgres (Neon or local). DATABASE_URL takes precedence over POSTGRES_DSN.
    database_url: str = Field(
        default="",
        validation_alias=AliasChoices("DATABASE_URL", "POSTGRES_DSN"),
    )

    @property
    def bind_addr(self) -> str:
        return f"{self.python_api_host}:{self.python_api_port}"


class AppKeys(BaseSettings):
    """One connected app's own keys, read as AppKeys(_env_prefix="github_"): GITHUB_CLIENT_ID and so on. See docs/Apps_Setup.md."""

    model_config = Settings.model_config

    client_id: str = ""
    client_secret: str = ""
    redirect_uri: str = ""  # only when it isn't <web_app_url>/apps/<app>
    webhook_secret: str = ""  # GitHub: signs what it tells us, so routines can start from it
    app_slug: str = ""  # GitHub: the end of github.com/apps/<slug>, for the link where users pick repositories
