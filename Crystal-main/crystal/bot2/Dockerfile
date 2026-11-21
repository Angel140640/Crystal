FROM python:3.11-slim

WORKDIR /app

# ffmpeg é usado por moviepy (cogs de memes/mídia)
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "main.py"]
