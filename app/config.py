from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, AliasChoices

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)
    database_url: str = ""
    hf_token: str = Field(default="", validation_alias=AliasChoices("HF_ACCESS_TOKEN", "HF_TOKEN"))
    github_token: str = Field(default="", validation_alias=AliasChoices("GH_ACCESS_TOKEN", "GITHUB_TOKEN"))
    app_signing_key: str = ""
    app_env: str = "development"
    d1_worker_url: str = ""
    sync_secret: str = ""
    max_repositories_per_export: int = 50
    max_files_per_repository: int = 5000
    max_file_bytes: int = 300_000
    max_total_download_bytes: int = 50_000_000
    export_batch_size: int = 50

settings = Settings()
