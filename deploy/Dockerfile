FROM rust:1-bookworm AS engine
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY src src
RUN cargo build --locked --release

FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN useradd --uid 10001 --no-create-home pilot && mkdir .nudge && chown pilot:pilot .nudge
COPY pyproject.toml LICENSE ./
COPY nudge nudge
RUN pip install --no-cache-dir .
COPY --from=engine /src/target/release/nudge-engine /src/target/release/nudge-rsi-score /src/target/release/nudge-rsi-run /src/target/release/nudge-report target/release/
COPY --from=engine /src/target/release/nudge-mcp /usr/local/bin/nudge-mcp
COPY deploy/start.sh /usr/local/bin/start-nudge
USER pilot
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["start-nudge"]
