FROM python:3.14-slim-bookworm AS builder

WORKDIR /app

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY pyproject.toml ./
COPY jarvis_ai ./jarvis_ai
# Files keep the permissions they had on the computer that built this; the app user must be able to read them.
RUN chmod -R a+rX jarvis_ai && pip install --prefix=/install .

FROM python:3.14-slim-bookworm

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/install/bin:$PATH" \
    PYTHONPATH="/install/lib/python3.14/site-packages"

# Playwright's helper needs it, and the slim image leaves it out.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*

RUN useradd --system --uid 1000 --create-home app

COPY --from=builder /install /install
COPY --from=builder /app/jarvis_ai ./jarvis_ai

USER app

# Stops the build when bots could not use websites.
RUN python -c "from playwright.sync_api import sync_playwright as p; p().start().stop()"

EXPOSE 8000

CMD ["uvicorn", "jarvis_ai.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
