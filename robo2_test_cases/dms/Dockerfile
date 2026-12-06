FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ALLURE_VERSION=2.30.0

# Install Java (for Allure CLI) and basic utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    default-jre-headless \
    && curl -fsSL "https://github.com/allure-framework/allure2/releases/download/${ALLURE_VERSION}/allure-${ALLURE_VERSION}.tgz" \
       | tar -xz -C /opt \
    && ln -s "/opt/allure-${ALLURE_VERSION}/bin/allure" /usr/local/bin/allure \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt

COPY . .

# Install the remote-browser hook into container site-packages ONLY (never affects local Windows/Terminal)
RUN SITE_DIR=$(python -c "import site; print(site.getsitepackages()[0])") && \
    cp /app/web_runner/sitecustomize.py "${SITE_DIR}/sitecustomize.py"

# Share downloads folder with the Selenium container
RUN mkdir -p /shared/downloads /app/web_reports && \
    chmod 777 /shared/downloads && \
    rm -rf /root/Downloads && \
    ln -s /shared/downloads /root/Downloads

EXPOSE 8000

CMD ["uvicorn", "web_runner.web_app:app", "--host", "localhost", "--port", "8000"]