FROM python:3.12-slim-bookworm
RUN pip install --no-cache-dir "openvino==2025.2.0" "opencv-python-headless>=4.9,<5" "numpy<2.3" pyyaml
COPY . /app
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["nice", "-n", "10", "python", "/app/server.py"]
