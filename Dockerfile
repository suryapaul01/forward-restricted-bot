FROM python:3.12.1-slim-bookworm
WORKDIR /app

# Install system dependencies (ffmpeg = playable video parts for files over 2 GB)
RUN apt-get update && apt-get install -y \
    gcc \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Copy and install Python dependencies
COPY requirements.txt requirements.txt
RUN pip3 install --no-cache-dir --upgrade pip && \
    pip3 install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create downloads directory
RUN mkdir -p downloads

# Web server + bot; start.sh restarts the bot automatically if it stops
CMD ["bash", "start.sh"]
