# 看山 × 空山 — Flask 后端 + React 构建产物一体化镜像（腾讯云开发 CloudRun）
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=5000

WORKDIR /app

# 依赖单独成层，便于缓存
COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt gunicorn==22.0.0

# 应用代码；凭据按用户选择随 config.yaml 打包进镜像（不入公开仓库）
COPY backend/ /app/backend/
COPY raw_py/ /app/raw_py/
COPY encourage.md /app/encourage.md
COPY cloudrun/flask_secret.txt /app/cloudrun/flask_secret.txt
COPY frontend/dist/ /app/frontend/dist/

EXPOSE 5000

# 监听 0.0.0.0 + 平台注入的 PORT；单进程多线程，会话为客户端签名 Cookie，无本地状态
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 4 --timeout 120 --access-logfile - --error-logfile - backend.app:app"]
