# TODO (YOU write this) — containerize the fraud-detection API. This is a graded
# Unit 10 objective ("Containerization", 14 pts). Requirements:
#
#   - Multi-stage build: a builder stage that installs from requirements.txt,
#     and a slim runtime stage that copies only what it needs.
#   - Copy the application code (src/), plus models/ and data/.
#   - Run as a NON-ROOT user (security).
#   - Add a HEALTHCHECK that hits  GET /health  on port 8000.
#   - EXPOSE 8000 and start the API with:
#       uvicorn src.api.main:app --host 0.0.0.0 --port 8000
#
# Tips: base image python:3.11-slim; `pip install --prefix=/install` in the
# builder, then copy /install into the runtime stage. Test it with:
#   docker build -t fraud-api .
#   docker run --rm -p 8000:8000 fraud-api   # then curl http://localhost:8000/health
#
# (Kafka + Redis are already provided for you in docker-compose.yml — you only
#  need to containerize YOUR app and wire it in.)

# syntax = docker/dockerfile:1

# Stage 1: Builder
# Installs dependencies into an isolated prefix so the runtime stage never
# needs a compiler toolchain or pip's build cache
FROM python:3.11-slim AS Builder

WORKDIR /build

# Build-essential is only needed here, in case any dependency (e.g. numpy/
# scikit-learn) has to compile from data source on this platform. It never
# makes it into the runtime image.
RUN apt-get update \ 
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


# Stage 2: Runtime
#Slim image, no compiler, no build cache - just installed packaages and
# the application code.
FROM python:3.11-slim AS runtime

WORKDIR /app

# Bring in the packages installed in the builder stage.
COPY --from=builder /install /usr/local

# Application code, and artifacts the app needs at runtime.
COPY src/ ./src/
COPY models/ ./models/
COPY data/ ./data/

# Run as a non-root user (security requirement).
RUN groupadd --system appgroup \
    && useradd --system --gid appgroup --no-create-home appuser \
    && chown -R appuser:appgroup /app
USER appuser

EXPOSE 8000

# Uses the stdlib (urllib) instead of curl/wget so we don;t need to install
# extra packages just for the healthcheck.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)" || exit 1

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", " 8000"]