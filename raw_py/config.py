"""读取 config.yaml 中的鉴权与运行配置。

优先级：命令行参数 > 环境变量 > config.yaml > 内置默认值。
Access Secret 属于敏感凭据，任何打印/日志都必须走 mask_secret()。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_PATH = "config.yaml"
DEFAULT_BASE_URL = "https://developer.zhihu.com"
DEFAULT_OAUTH_BASE_URL = "https://openapi.zhihu.com"
ENV_SECRET = "ZHIHU_ACCESS_SECRET"
ENV_OAUTH = "ZHIHU_OAUTH_TOKEN"
ENV_COOKIE = "ZHIHU_COOKIE"
ENV_APP_ID = "ZHIHU_APP_ID"
ENV_APP_KEY = "ZHIHU_APP_KEY"
ENV_REDIRECT_URI = "ZHIHU_REDIRECT_URI"  # OAuth 回调地址：部署到不同域名时由环境变量覆盖


class ConfigError(Exception):
    """配置缺失或格式错误。"""


@dataclass
class Config:
    access_secret: str = ""
    oauth_token: str = ""
    cookie: str = ""          # 站内只读页面（话题标签）用的登录 Cookie
    base_url: str = DEFAULT_BASE_URL
    oauth_base_url: str = DEFAULT_OAUTH_BASE_URL
    app_id: str = ""          # OAuth 应用凭证，向知乎申请
    app_key: str = ""         # OAuth 应用凭证，向知乎申请
    redirect_uri: str = ""    # OAuth 授权回调地址
    timeout: float = 20.0
    max_retries: int = 3
    retry_backoff: float = 2.0
    delay: float = 0.5
    out_dir: str = "data"
    formats: list = field(default_factory=lambda: ["json", "csv", "md"])
    source: str = "default"

    def require_secret(self) -> str:
        if not self.access_secret:
            raise ConfigError(
                "未配置 Access Secret。请任选其一：\n"
                f"  1) 复制 config.example.yaml 为 {DEFAULT_CONFIG_PATH}，填写 zhihu.access_secret\n"
                f"  2) 设置环境变量 {ENV_SECRET}\n"
                "  3) 命令行传入 --access-secret\n"
                "Access Secret 可在知乎开放平台控制台获取。"
            )
        return self.access_secret

    def require_app_credentials(self) -> tuple[str, str]:
        """返回 (app_id, app_key)，任一缺失时抛出 ConfigError。"""
        missing = [name for name, val in (("app_id", self.app_id), ("app_key", self.app_key)) if not val]
        if missing:
            raise ConfigError(
                f"未配置 OAuth 应用凭证：{', '.join(missing)}。请任选其一：\n"
                f"  1) 在 {DEFAULT_CONFIG_PATH} 的 zhihu.oauth 段填写 app_id / app_key\n"
                f"  2) 设置环境变量 {ENV_APP_ID} / {ENV_APP_KEY}\n"
                "  应用凭证需向 openplatform@zhihu.com 申请。"
            )
        return self.app_id, self.app_key


def mask_secret(secret: str) -> str:
    """脱敏显示凭据，只保留首尾各 4 位。"""
    if not secret:
        return "(空)"
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}{'*' * 6}{secret[-4:]}"


# --------------------------------------------------------------------------- #
# YAML 读取
# --------------------------------------------------------------------------- #
def parse_yaml(text: str) -> dict:
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - 依赖缺失时的提示路径
        raise ConfigError(
            "缺少依赖 PyYAML，无法解析 config.yaml。请在 zhihu_env 中安装：\n"
            "  conda activate zhihu_env && pip install -r requirements.txt"
        ) from exc
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise ConfigError("config.yaml 顶层必须是键值映射")
    return data


# --------------------------------------------------------------------------- #
def load_config(
    path: str | os.PathLike | None = None,
    *,
    access_secret: str | None = None,
    oauth_token: str | None = None,
    cookie: str | None = None,
    overrides: dict | None = None,
    env: dict | None = None,
) -> Config:
    """装载配置。path 不存在时不报错，仍允许用环境变量/命令行提供凭据。"""
    env = os.environ if env is None else env
    cfg = Config()
    target = Path(path or DEFAULT_CONFIG_PATH)

    if target.is_file():
        try:
            raw = parse_yaml(target.read_text(encoding="utf-8"))
        except ConfigError:
            raise
        except Exception as exc:  # YAML 语法错误
            raise ConfigError(f"解析 {target} 失败：{exc}") from exc
        zh = raw.get("zhihu") or {}
        ex = raw.get("export") or {}
        # 先校验顶层段落类型，再取子键：zhihu 若写成标量，zh.get 会抛 AttributeError
        if not isinstance(zh, dict) or not isinstance(ex, dict):
            raise ConfigError(f"{target} 的 zhihu / export 必须是键值映射")
        browser = zh.get("browser") or {}
        if not isinstance(browser, dict):
            raise ConfigError(f"{target} 的 zhihu.browser 必须是键值映射")
        cfg.access_secret = str(zh.get("access_secret") or "").strip()
        cfg.oauth_token = str(zh.get("oauth_token") or "").strip()
        cfg.cookie = str(zh.get("cookie") or browser.get("cookie") or "").strip()
        cfg.base_url = str(zh.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
        cfg.timeout = float(zh.get("timeout") or cfg.timeout)
        cfg.max_retries = int(zh.get("max_retries") or cfg.max_retries)
        cfg.retry_backoff = float(zh.get("retry_backoff") or cfg.retry_backoff)
        cfg.delay = float(zh.get("delay", cfg.delay) or 0)
        oauth_sec = zh.get("oauth") or {}
        if not isinstance(oauth_sec, dict):
            raise ConfigError(f"{target} 的 zhihu.oauth 必须是键值映射")
        cfg.app_id = str(oauth_sec.get("app_id") or "").strip()
        cfg.app_key = str(oauth_sec.get("app_key") or "").strip()
        cfg.redirect_uri = str(oauth_sec.get("redirect_uri") or "").strip()
        cfg.oauth_base_url = str(oauth_sec.get("base_url") or DEFAULT_OAUTH_BASE_URL).rstrip("/")
        cfg.out_dir = str(ex.get("out_dir") or cfg.out_dir)
        fmts = ex.get("formats")
        if isinstance(fmts, str):
            fmts = [f.strip() for f in fmts.split(",") if f.strip()]
        if fmts:
            cfg.formats = list(fmts)
        cfg.source = str(target)

    # 环境变量覆盖文件
    if env.get(ENV_SECRET):
        cfg.access_secret = env[ENV_SECRET].strip()
        cfg.source = f"{cfg.source} + env:{ENV_SECRET}" if cfg.source != "default" else f"env:{ENV_SECRET}"
    if env.get(ENV_OAUTH):
        cfg.oauth_token = env[ENV_OAUTH].strip()
    if env.get(ENV_COOKIE):
        cfg.cookie = env[ENV_COOKIE].strip()
    if env.get(ENV_APP_ID):
        cfg.app_id = env[ENV_APP_ID].strip()
    if env.get(ENV_APP_KEY):
        cfg.app_key = env[ENV_APP_KEY].strip()
    if env.get(ENV_REDIRECT_URI):
        cfg.redirect_uri = env[ENV_REDIRECT_URI].strip()

    # 命令行覆盖一切
    if access_secret:
        cfg.access_secret = access_secret.strip()
        cfg.source = "--access-secret"
    if oauth_token:
        cfg.oauth_token = oauth_token.strip()
    if cookie:
        cfg.cookie = cookie.strip()

    for key, value in (overrides or {}).items():
        if value is not None and hasattr(cfg, key):
            setattr(cfg, key, value)

    # 占位符视为未配置，避免拿模板值去请求
    _placeholder = re.compile(r"<.*>|your_\w+|填写.*")
    if _placeholder.fullmatch(cfg.access_secret or ""):
        cfg.access_secret = ""
    if _placeholder.fullmatch(cfg.cookie or ""):
        cfg.cookie = ""
    if _placeholder.fullmatch(cfg.app_id or ""):
        cfg.app_id = ""
    if _placeholder.fullmatch(cfg.app_key or ""):
        cfg.app_key = ""
    if _placeholder.fullmatch(cfg.redirect_uri or ""):
        cfg.redirect_uri = ""
    return cfg
