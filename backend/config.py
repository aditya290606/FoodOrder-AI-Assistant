from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://twiggy:twiggy_dev_password@localhost:5432/twiggy_genie"
    environment: str = "development"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    gemini_api_key: str = ""
    gemini_model: str = ""
    gemini_temperature: float = 0.2
    gemini_input_cost_per_million: float = 0.10
    gemini_output_cost_per_million: float = 0.40
    mcp_url: str = "http://127.0.0.1:8000/mcp"
    max_agent_tool_calls: int = 8
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    confirmation_ttl_seconds: int = 300  # 5 minutes
    high_value_threshold_paise: int = 200_000  # ₹2,000
    delivery_fee_paise: int = 4_000  # ₹40 flat delivery fee
    tax_rate: float = 0.05  # 5% GST
    minutes_per_km: float = 4.0
    sim_step_seconds: int = 20
    dev_endpoints: bool = False
    eval_endpoints: bool = False
    enable_order_simulator: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
