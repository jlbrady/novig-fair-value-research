FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml requirements-dev.lock ./
COPY src ./src
RUN pip install --no-cache-dir -c requirements-dev.lock .
COPY config ./config
COPY scripts ./scripts
COPY research ./research
# Read-only research image: the default command serves the read API. The research CLI
# remains available as `docker run <image> kalshi-research ...`.
ENV PYTHONPATH=/app/src \
    DATABASE_URL=sqlite:////data/research.db \
    API_DEFAULT_ENVIRONMENT=live
EXPOSE 8000
ENTRYPOINT []
CMD ["/app/scripts/docker_entrypoint.sh"]
