import os
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    prometheus_url: str = "http://prometheus:9090"
    loki_url: str = "http://loki:3100"
    alertmanager_url: str = "http://alertmanager:9093"
    grafana_url: str = "http://grafana:3000"
    grafana_public_url: str = "http://localhost:3000"
    ui_public_url: str = "http://localhost:8080"  # public base URL of the AlertOps UI (for deep links in notifications)
    grafana_api_key: str = ""
    grafana_user: str = "admin"
    grafana_password: str = "admin"
    data_dir: str = "/app/data"
    rules_dir: str = "/app/rules"
    loki_rules_dir: str = "/app/loki-rules"

    llm_provider: str = "deepseek"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"

    # Alert history cleanup settings
    alert_history_retention_days: int = 90
    alert_history_cleanup_action: str = "delete"  # "delete" or "archive"

    # Test query settings
    query_test_timeout: float = 30.0  # seconds

    # Authentication settings
    auth_enabled: bool = True
    auth_admin_username: str = "admin"
    auth_admin_password: str = "Admin"
    auth_jwt_secret: str = "alertops-secret-change-me"
    auth_jwt_expiration_hours: int = 3

    # Status page settings
    status_page_enabled: bool = False
    status_page_title: str = "AlertOps Status"
    status_page_logo_url: str = ""
    status_page_footer_text: str = "Powered by AlertOps"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()