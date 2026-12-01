FROM rust:1-bookworm AS engine
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY src src
RUN cargo build --locked --release

FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates libdigest-sha-perl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY scripts/promtool.sh scripts/promtool.sh
RUN scripts/promtool.sh && mv .nudge/bin/promtool /usr/local/bin/promtool
COPY targets targets
RUN git clone -q --depth 1 --branch 3.1.2 https://github.com/pallets/flask.git mock/backend/flask && \
    git clone -q --depth 1 --branch v3.5.0 https://github.com/prometheus/prometheus.git mock/sre/prometheus && \
    useradd --uid 10001 --no-create-home pilot && chown -R pilot:pilot mock .nudge
COPY pyproject.toml ./
COPY nudge nudge
RUN pip install --no-cache-dir . Flask==3.1.2 pytest==8.4.2
COPY --from=engine /src/target/release/nudge-engine target/release/nudge-engine
COPY --from=engine /src/target/release/nudge-mcp /usr/local/bin/nudge-mcp
COPY deploy/start.sh /usr/local/bin/start-nudge
USER pilot
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["start-nudge"]
