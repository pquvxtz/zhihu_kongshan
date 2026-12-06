"""看山×空山 — Flask 应用入口（T0 骨架 + T3 登录链路 + T14 静态托管）。

启动：
    conda activate zhihu_env
    python -m backend.app        # 从项目根目录运行
或：
    python backend/app.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# 允许 `python backend/app.py` 直接运行时找到项目根
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from flask import Flask, jsonify, request, send_from_directory  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

from backend.routes.auth import bp as auth_bp  # noqa: E402
from backend.routes.health import bp as health_bp  # noqa: E402
from backend.routes.home import bp as home_bp  # noqa: E402
from backend.routes.submit import bp as submit_bp  # noqa: E402
from backend.routes.recommend import bp as recommend_bp  # noqa: E402
from backend.services.auth import is_logged_in  # noqa: E402
from backend.settings import LOGIN_REQUIRED_MSG  # noqa: E402

# 需要登录的接口前缀
LOGIN_REQUIRED_PREFIXES = ("/api/home", "/api/submit", "/api/recommend")

# 前端构建产物目录（Vite build 输出）
_DIST = _ROOT / "frontend" / "dist"


def _secret_key() -> str:
    """会话签名密钥：优先环境变量，其次容器内的随机密钥文件。"""
    env_key = os.environ.get("FLASK_SECRET_KEY", "").strip()
    if env_key:
        return env_key
    key_file = _ROOT / "cloudrun" / "flask_secret.txt"
    if key_file.is_file():
        file_key = key_file.read_text(encoding="utf-8").strip()
        if file_key:
            return file_key
    return "dev-only-secret-change-me"


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    # 云托管网关会转发 X-Forwarded-*，让 Flask 生成正确的 https / 外部回调地址
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)
    app.config["SECRET_KEY"] = _secret_key()
    app.config["FRONTEND_URL"] = os.environ.get("FRONTEND_URL", "http://127.0.0.1:5000")
    # C-08：会话不持久化，仅存客户端 cookie（签名的 session cookie）
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # 云托管为 HTTPS 部署时通过 SESSION_COOKIE_SECURE=1 开启；本地 HTTP 开发默认关闭
    app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(home_bp)
    app.register_blueprint(submit_bp)
    app.register_blueprint(recommend_bp)

    @app.before_request
    def require_login():
        if request.path.startswith(LOGIN_REQUIRED_PREFIXES) and not is_logged_in():
            return jsonify({"error": LOGIN_REQUIRED_MSG}), 401

    @app.get("/api/health-root")
    def api_root():
        return jsonify({"name": "看山×空山", "status": "running"})

    @app.get("/pressure_png/<filename>")
    def pressure_image(filename):
        # 图片已迁移到前端 public/pressure_png/，Vite 构建后复制到 dist/pressure_png/
        return send_from_directory(str(_DIST / "pressure_png"), filename)

    @app.get("/assets/<path:filename>")
    def spa_assets(filename):
        return send_from_directory(str(_DIST / "assets"), filename)

    @app.get("/")
    def index():
        index_file = _DIST / "index.html"
        if index_file.is_file():
            return send_from_directory(str(_DIST), "index.html")
        return jsonify({"name": "看山×空山", "status": "running", "note": "前端未构建"})

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    # 云托管容器需监听 0.0.0.0 才能通过网关健康检查
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
