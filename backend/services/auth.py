"""OAuth 登录服务（T3）。

Spike 结论落地：
- M-01：配置从 `zhihu.oauth` 读取（config.yaml 已修正）。
- M-04：`exchange_token` 不返回 state，state 校验必须由本层在回调时完成。
- S-01：知乎 OAuth 文档（api_md/OAuth.md.txt）的 authorize URL 与回调**不含 state 参数**；
  知乎只回调 `authorization_code`。因此采用「双通道」校验：
    1. 生成随机 state，写入 session，并通过 authorize_url 的 state 参数发出（若 provider 回显则严格比对）；
    2. 回调未带回 state 时，回退到 session 中的 pending 标记 + 时间窗，
       确保只有本会话近期发起过登录才能完成回调（防 CSRF）。
  不把 state 拼进 redirect_uri，避免破坏知乎对申请时登记回调地址的精确匹配。
"""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from urllib.parse import parse_qs

from flask import session

from .zhihu_client import build_oauth_client

STATE_SESSION_KEY = "oauth_state"
PENDING_SESSION_KEY = "oauth_pending_at"
TOKEN_SESSION_KEY = "oauth_token"
USER_SESSION_KEY = "oauth_user"
PENDING_TTL_SECONDS = 600  # 10 分钟内未完成回调即失效


@dataclass(frozen=True)
class LoginResult:
    authorize_url: str
    state: str


def begin_login() -> LoginResult:
    """生成授权跳转 URL；state 写入 session。"""
    client = build_oauth_client()
    if not client.redirect_uri:
        raise ValueError("未配置 zhihu.oauth.redirect_uri")

    state = secrets.token_urlsafe(24)
    session[STATE_SESSION_KEY] = state
    session[PENDING_SESSION_KEY] = int(time.time())

    authorize_url = client.authorize_url(state=state)
    return LoginResult(authorize_url=authorize_url, state=state)


def handle_callback(*, query_string: str) -> dict:
    """处理回调：校验 state/pending → 换 token → 取用户信息 → 写会话。"""
    fields = parse_qs(query_string)
    code = (fields.get("authorization_code") or fields.get("code") or [""])[0].strip()
    returned_state = (fields.get("state") or [""])[0].strip()

    if not code:
        raise ValueError("回调缺少 authorization_code")

    expected_state = session.get(STATE_SESSION_KEY) or ""
    if returned_state:
        # provider 回显了 state（非知乎现状）：严格比对
        if not expected_state or returned_state != expected_state:
            raise ValueError("state 校验失败，疑似 CSRF 攻击")
    else:
        # 知乎现状不回显 state：回退到 pending 标记，确保本会话近期发起过登录
        pending_at = int(session.get(PENDING_SESSION_KEY) or 0)
        if not expected_state or not pending_at or int(time.time()) - pending_at > PENDING_TTL_SECONDS:
            raise ValueError("登录会话已过期或尚未发起，请重新登录")

    client = build_oauth_client()
    token = client.exchange_token(code)
    user = client.user_info(token["access_token"])

    session[TOKEN_SESSION_KEY] = token
    session[USER_SESSION_KEY] = user
    session.pop(STATE_SESSION_KEY, None)
    session.pop(PENDING_SESSION_KEY, None)
    return {"user": user, "token": token}


def is_logged_in() -> bool:
    return bool(session.get(TOKEN_SESSION_KEY))


def current_user() -> dict | None:
    return session.get(USER_SESSION_KEY)


def logout() -> None:
    for key in (TOKEN_SESSION_KEY, USER_SESSION_KEY, STATE_SESSION_KEY, PENDING_SESSION_KEY):
        session.pop(key, None)
