# AgentCore Runtime only runs linux/arm64 images. Apple Silicon Macs build
# arm64 natively; on Intel add:  --platform linux/arm64
FROM python:3.12-slim
WORKDIR /app
COPY app.py .
# Don't run as root: smaller blast radius if the agent is tricked into
# doing something it shouldn't.
RUN useradd --create-home agent
USER agent
EXPOSE 8080
CMD ["python", "app.py"]
