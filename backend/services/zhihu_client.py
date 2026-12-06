"""知乎 API 客户端适配层。

复用 `raw_py/zhihu_api.py`，把 raw_py 目录加入 sys.path（该目录下模块采用
平铺导入，如 `from config import Config`），避免与 backend 包的同名模块冲突。
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_RAW_PY = _PROJECT_ROOT / "raw_py"
if str(_RAW_PY) not in sys.path:
    sys.path.insert(0, str(_RAW_PY))

from config import Config, load_config  # noqa: E402  (raw_py/config.py)
from zhihu_api import (  # noqa: E402
    AuthError,
    ParamError,
    RateLimited,
    ZhihuError,
    ZhihuOAuthClient,
    ZhihuOpenClient,
)

__all__ = [
    "Config",
    "load_config",
    "ZhihuOpenClient",
    "ZhihuOAuthClient",
    "ZhihuError",
    "AuthError",
    "ParamError",
    "RateLimited",
    "PROJECT_ROOT",
    "RAW_PY_DIR",
]

PROJECT_ROOT = _PROJECT_ROOT
RAW_PY_DIR = _RAW_PY
CONFIG_PATH = _RAW_PY / "config.yaml"


_cfg_lock = threading.Lock()
_cfg_cache: tuple[float | None, Config] | None = None


def load_cfg() -> Config:
    """加载配置（凭据仅在后端）；按文件 mtime 缓存，避免重复 YAML 解析。"""
    global _cfg_cache
    try:
        mtime = CONFIG_PATH.stat().st_mtime
    except OSError:
        mtime = None
    with _cfg_lock:
        if _cfg_cache and _cfg_cache[0] == mtime:
            return _cfg_cache[1]
        cfg = load_config(str(CONFIG_PATH))
        _cfg_cache = (mtime, cfg)
        return cfg


def build_open_client(cfg: Config | None = None, **kwargs):
    """构造开放平台客户端；配置未传时从 raw_py/config.yaml 加载。"""
    cfg = cfg or load_cfg()
    return ZhihuOpenClient.from_config(cfg, **kwargs)


def site_cookie(cfg: Config | None = None) -> str:
    """站内只读取数 Cookie（脱敏输出由调用方负责）。"""
    cfg = cfg or load_cfg()
    return (cfg.cookie or "").strip()


def build_oauth_client(cfg: Config | None = None, redirect_uri: str = "", **kwargs):
    """构造 OAuth 客户端；配置未传时从 raw_py/config.yaml 加载。"""
    cfg = cfg or load_cfg()
    client = ZhihuOAuthClient.from_config(cfg, **kwargs)
    if redirect_uri:
        client.redirect_uri = redirect_uri
    return client
