from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = ""
    github_token: str = ""
    gitlab_token: str = ""
    hf_token: str = ""
    codeberg_token: str = ""
    app_signing_key: str = ""
    app_env: str = "development"
    app_access_username: str = "owner"
    app_access_password: str = ""
    d1_worker_url: str = ""
    sync_secret: str = ""
    max_repositories_per_export: int = 20
    max_files_per_repository: int = 5000
    max_file_bytes: int = 300_000
    max_total_download_bytes: int = 50_000_000
    export_batch_size: int = 50

settings = Settings()
