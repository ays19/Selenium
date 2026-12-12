FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ALLURE_VERSION=2.30.0 \
    DISPLAY=:99 \
    CHROME_BIN=/usr/bin/chromium \
    CHROMEDRIVER_PATH=/usr/bin/chromedriver \
    ROBO2_SKIP_EXCEL=1 \
    PORT=7860 \
    HOME=/home/user

# Install Chromium, ChromeDriver, Xvfb (live screen stream), Java (Allure CLI), and fonts
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    chromium-driver \
    xvfb \
    curl \
    default-jre-headless \
    fonts-liberation \
    && curl -fsSL "https://github.com/allure-framework/allure2/releases/download/${ALLURE_VERSION}/allure-${ALLURE_VERSION}.tgz" \
       | tar -xz -C /opt \
    && ln -s "/opt/allure-${ALLURE_VERSION}/bin/allure" /usr/local/bin/allure \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces runs containers as non-root UID 1000
RUN useradd -m -u 1000 user

WORKDIR /app

COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt

COPY --chown=user:user . .

# Install Linux container Chrome hook into site-packages (never affects local Windows)
RUN SITE_DIR=$(python -c "import site; print(site.getsitepackages()[0])") && \
    cp /app/web_runner/sitecustomize.py "${SITE_DIR}/sitecustomize.py"

# Pre-create writable runtime directories owned by UID 1000
RUN mkdir -p \
    /app/web_reports \
    /app/downloads \
    /app/logs \
    /app/screenshots \
    /app/allure-results \
    /app/core/logs \
    /app/report/logs \
    /app/configurable/logs \
    /app/workflow/logs \
    /app/workflow/SanityTestingWorkflow/results \
    /app/workflow/SanityTestingWorkflow/downloads \
    /app/workflow/SanityTestingWorkflow/screenshots \
    && chown -R user:user /app

USER user

EXPOSE 7860

CMD ["sh", "-c", "Xvfb :99 -screen 0 1920x1080x24 -nolisten tcp & exec uvicorn web_runner.web_app:app --host 0.0.0.0 --port ${PORT:-7860}"]
