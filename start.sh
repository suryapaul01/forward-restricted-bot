#!/bin/bash

# Startup script for Restricted Content Download Bot
# Runs the web server (health checks) and keeps the bot running:
# if the bot stops for any reason (crash, freeze, /restart, scheduled
# refresh), it is started again automatically. No redeploy needed.

echo "========================================"
echo "Starting Restricted Content Download Bot"
echo "Made by: Surya (@tataa_sumo)"
echo "========================================"

mkdir -p downloads

# Web server in background (health checks for Render/Koyeb/Railway/Heroku)
echo "Starting web server on port ${PORT:-8080}..."
gunicorn app:app --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 4 --timeout 120 &
WEB_PID=$!

# Stop cleanly when the platform stops the container
trap 'echo "Shutting down..."; kill $BOT_PID $WEB_PID 2>/dev/null; exit 0' SIGTERM SIGINT

sleep 2

FAST_CRASHES=0
while true; do
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting Telegram bot..."
    STARTED=$(date +%s)
    python3 bot.py &
    BOT_PID=$!
    wait $BOT_PID
    CODE=$?
    RAN=$(( $(date +%s) - STARTED ))
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Bot stopped (exit code $CODE after ${RAN}s)"

    # Crashing right after start usually means a config problem
    # (wrong token, DB down): wait longer each time instead of hammering.
    if [ "$RAN" -lt 60 ]; then
        FAST_CRASHES=$((FAST_CRASHES + 1))
    else
        FAST_CRASHES=0
    fi
    DELAY=$(( FAST_CRASHES * 10 ))
    [ "$DELAY" -gt 120 ] && DELAY=120
    [ "$DELAY" -lt 3 ] && DELAY=3
    echo "Restarting in ${DELAY}s..."
    sleep "$DELAY"
done
