"""健康检查路由（T0 骨架冒烟用）。"""
from __future__ import annotations

from flask import Blueprint, jsonify

bp = Blueprint("health", __name__)


@bp.get("/api/health")
def health():
    return jsonify({"status": "ok", "service": "kanshan-kongshan"})
