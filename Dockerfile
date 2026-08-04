FROM nvidia/cuda:12.3.2-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1
ENV PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
ENV NVIDIA_VISIBLE_DEVICES=all
ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility
ENV PYTHONPATH=/app

WORKDIR /app

# Install system dependencies
RUN set -eux; \
      apt-get -o Acquire::Retries=5 update; \
      apt-get install -y --no-install-recommends \
          python3 \
          python3-pip \
          python3-venv \
          libglib2.0-0 \
          libgl1 \
          libgomp1 \
          libsm6 \
          libxext6 \
          libxrender1 \
          fonts-noto-cjk \
          curl \
          ca-certificates; \
      rm -rf /var/lib/apt/lists/*

# Copy and install Python dependencies
COPY requirements.txt /app/requirements.txt

RUN python3 -m pip install --upgrade setuptools wheel --retries 5 --timeout 60

RUN python3 -m pip install \
        torch==2.5.1+cu118 \
        torchvision==0.20.1+cu118 \
        --retries 5 \
        --timeout 120 \
        --index-url https://download.pytorch.org/whl/cu118

RUN python3 -m pip install -r /app/requirements.txt --retries 5 --timeout 60

# Copy application code
COPY backend /app/backend
# 说明: 不再 COPY config（含真实 MiniMax/Doubao API key 的 config/config.yaml 不进镜像）。
# 运行时配置由 docker-compose.yml 的 volume 挂载 ./config:/app/config 提供。

EXPOSE 8018

# Start backend API server
CMD ["python3", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8018"]
