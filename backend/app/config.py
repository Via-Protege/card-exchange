from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./exchange.db"
    session_secret: str = "dev-only-insecure-secret-change-me"
    session_ttl_seconds: int = 60 * 60 * 24 * 14
    session_cookie_secure: bool = False
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    frontend_url: str = "http://localhost:3000"

    # Demo beta: test money, demo ownership, admin-only mail-in, no ship-out.
    demo_mode: bool = True

    # Dorothy grading service. Empty URL = fake grader (local development only).
    dorothy_url: str = ""
    dorothy_service_key: str = ""

    # Stripe. Empty secret key = built-in fake gateway.
    stripe_secret_key: str = ""
    stripe_publishable_key: str = ""
    stripe_webhook_secret: str = ""

    bcrypt_rounds: int = 12
    upload_dir: str = "./uploads"
    max_image_bytes: int = 10 * 1024 * 1024
    platform_fee_bps: int = 300  # 3%, paid by the seller
    order_max_days: int = 7  # card authorizations expire after about 7 days
    seller_decision_days: int = 7

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
