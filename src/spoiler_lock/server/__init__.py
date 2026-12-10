"""FastAPI 服务端模块导出。"""

from spoiler_lock.server.app import app, create_app

__all__ = ["app", "create_app"]
