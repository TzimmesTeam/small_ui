from pydantic_settings import BaseSettings
from dataclasses import dataclass


class Settings(BaseSettings):
    # PostgreSQL
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str = "postgres"
    postgres_password: str = "postgres"
    postgres_db: str = "control_plane"

    # Control Plane
    control_plane_url: str = "http://127.0.0.1:18081"

    # S3
    s3_endpoint_url: str = "http://127.0.0.1:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_raw_bucket: str = "raw"

    # Data Prep
    data_prep_url: str = "http://127.0.0.1:18080"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@dataclass
class Config:
    pg_host: str = "127.0.0.1"
    pg_port: int = 5432
    pg_user: str = "postgres"
    pg_password: str = "postgres"
    pg_database: str = "control_plane"
    cp_url: str = "http://127.0.0.1:18081"
    refresh_interval: float = 2.0


settings = Settings()
config = Config()