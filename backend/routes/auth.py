"""OAuth 登录路由（T3）。"""
from __future__ import annotations

from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, redirect, request

from backend.services import auth as auth_service
from backend.settings import LOGIN_REQUIRED_MSG

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

# 前端地址（回调后跳回）；开发态默认 Vite 端口，可由环境变量覆盖
FRONTEND_URL = "http://127.0.0.1:5173"


def _frontend_url() -> str:
    return current_app.config.get("FRONTEND_URL", FRONTEND_URL)


@bp.get("/login")
def login():
    """前端点击登录时调用：返回授权跳转 URL（凭据不进前端）。"""
    try:
        result = auth_service.begin_login()
    except Exception as exc:  # 配置缺失等
        return jsonify({"error": f"无法发起登录：{exc}"}), 500
    return jsonify({"authorize_url": result.authorize_url})


@bp.get("/callback")
def callback():
    """知乎授权回调：code 换 token、写会话、跳回前端。"""
    try:
        auth_service.handle_callback(query_string=request.query_string.decode("utf-8"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 401
    except Exception as exc:
        return jsonify({"error": f"登录失败：{exc}"}), 500
    return redirect(f"{_frontend_url()}/?login=success", code=302)


@bp.get("/me")
def me():
    user = auth_service.current_user()
    if not auth_service.is_logged_in():
        return jsonify({"error": LOGIN_REQUIRED_MSG}), 401
    return jsonify({"logged_in": True, "user": user})


@bp.post("/logout")
def logout():
    auth_service.logout()
    return jsonify({"ok": True})
