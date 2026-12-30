"""SpoilerLock 运行时配置管理。"""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_project_root() -> Path:
    """获取项目根目录，优先定位包含 data/packs 的上级目录。"""
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd()


PROJECT_ROOT = _default_project_root()


class Settings(BaseSettings):
    """应用全局配置，支持通过环境变量或 .env 文件覆盖。"""

    llm_mode: Literal["mock", "openai"] = "mock"
    api_base: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    request_timeout: float = 30.0

    embedding_mode: Literal["local", "openai"] = "local"
    embedding_api_base: str = ""
    embedding_api_key: str = ""
    embedding_model: str = "BAAI/bge-m3"

    db_path: str = str(PROJECT_ROOT / "data" / "spoiler_lock.db")
    packs_dir: str = str(PROJECT_ROOT / "data" / "packs")
    hub_packs_dir: str = ""
    # The ID is an origin allowlist entry, never a credential.
    extension_id: str = Field(default="", pattern=r"^(?:[a-p]{32})?$")

    model_config = SettingsConfigDict(
        env_prefix="SPOILER_LOCK_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


def get_settings() -> Settings:
    """实例化并返回最新配置。"""
    return Settings()
