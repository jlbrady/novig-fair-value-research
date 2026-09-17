FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml requirements-dev.lock ./
COPY src ./src
RUN pip install --no-cache-dir -c requirements-dev.lock .
COPY config ./config
ENTRYPOINT ["kalshi-research"]
CMD ["--help"]
