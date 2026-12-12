FROM python:3.10-slim

WORKDIR /app

# Install minimal system libs required by pdfplumber/pillow if needed
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Ensure demo SQLite DB & sample PDFs exist inside the container
RUN python scripts/seed_demo_data.py

ENV PORT=7860
EXPOSE 7860

CMD ["sh", "-c", "streamlit run app.py --server.port=${PORT:-7860} --server.address=0.0.0.0 --server.headless=true"]
