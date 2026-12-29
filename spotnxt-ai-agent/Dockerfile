# ================================
# Builder stage
# ================================
FROM python:3.11-slim-bookworm AS builder

WORKDIR /usr/src/app

RUN apt-get update && \
    apt-get install -y gcc libpq-dev --no-install-recommends && \
    rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade pip

COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir=/wheels -r requirements.txt

# ================================
# Runtime stage
# ================================
FROM python:3.11-slim-bookworm

# Create non-root user for security
RUN groupadd -r appuser && useradd -r -g appuser appuser

# Install runtime dependencies
RUN apt-get update && \
    apt-get install -y libpq5 netcat-openbsd --no-install-recommends && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install dependencies from builder
COPY --from=builder /wheels /wheels
RUN pip install --no-cache /wheels/*

# Set Playwright browsers path so that it is installed globally and accessible by the non-root user
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Install Playwright browser (chromium) and system dependencies
RUN playwright install --with-deps chromium && \
    chmod -R 775 /ms-playwright

# Copy application source
COPY . /app

# Fix permissions for the entrypoint and app directory
RUN sed -i 's/\r$//' /app/entrypoint.sh && \
    chmod +x /app/entrypoint.sh && \
    chown -R appuser:appuser /app

# Switch to non-root user
USER appuser

# Environment defaults
ENV PYTHONUNBUFFERED=1 \
    PORT=8080 \
    RUN_MIGRATIONS=false

# Use the shell script to manage startup logic
ENTRYPOINT ["/app/entrypoint.sh"]