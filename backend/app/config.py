from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        protected_namespaces=("settings_",),
    )

    app_env: str = "dev"
    log_level: str = "INFO"

    database_url: str
    chroma_host: str = "localhost"
    chroma_port: int = 8001

    openai_api_key: str
    openai_base_url: str = "https://api.openai.com/v1"
    model_primary: str = "gpt-4o-mini"
    model_escalation: str = "gpt-4o"
    model_embedding: str = "text-embedding-3-small"

    webhook_hmac_secret: str = "replace-me"
    # Empty by default so operator APIs fail closed until explicitly configured.
    operator_bearer_token: str = ""

    max_agent_steps: int = 8
    max_conversation_cost_usd: float = 0.10
    max_validation_retries: int = 2
    default_confidence_threshold: float = 0.75

    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
