# Avito Image Scraper Container
# Validates: REQ-INF-002 (Worker isolation with Xvfb)
# Uses official Playwright image with pre-installed browsers

FROM mcr.microsoft.com/playwright/python:v1.57.0-noble

# Install only Xvfb (browser deps already in image)
RUN apt-get update && apt-get install -y xvfb && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "app.main"]
