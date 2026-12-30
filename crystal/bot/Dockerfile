FROM python:3.11-slim

WORKDIR /app

# ffmpeg é usado por moviepy (cogs de memes/mídia)
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# INSTANCE=1 → crystal (shards 0,1) | INSTANCE=2 → arcane (shards 2,3)
ENV INSTANCE=1 CRYSTAL_GATEWAY=1
CMD ["python", "app.py"]
