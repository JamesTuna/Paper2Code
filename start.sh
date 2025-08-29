#!/bin/bash

# Configuration parameters
FRONTEND_PORT=${FRONTEND_PORT:-3000}
BACKEND_PORT=${BACKEND_PORT:-8000}
MAX_CONCURRENT_PROCESSING=${MAX_CONCURRENT_PROCESSING:-2}

echo "Starting Paper2Code Service..."
echo "Frontend Port: $FRONTEND_PORT"
echo "Backend Port: $BACKEND_PORT" 
echo "Max Concurrent Processing: $MAX_CONCURRENT_PROCESSING"

# Check if Redis is running
if ! pgrep -x "redis-server" > /dev/null; then
    echo "Starting Redis..."
    redis-server --daemonize yes
    sleep 2  # Wait for Redis to start
fi

# Initialize database and queue state
echo "Initializing database..."
cd backend
python3 -c "from database import init_db; init_db(); print('Database initialized')"

echo "Resetting queue state..."
python3 -c "
from database import SessionLocal, Paper, TaskStatus
import redis

# Connect to Redis and database
redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
db = SessionLocal()

try:
    # Count actual processing tasks
    processing_count = db.query(Paper).filter(Paper.status == TaskStatus.PROCESSING).count()
    
    # Reset Redis counter to match database
    redis_client.set('processing_count', processing_count)
    
    print(f'✅ Queue synchronized: {processing_count} processing tasks')
finally:
    db.close()
"

# Start Celery worker in background
echo "Starting Celery worker..."
celery -A tasks worker --loglevel=info &
CELERY_PID=$!

# Start FastAPI backend
echo "Starting FastAPI backend..."
uvicorn main:app --reload --host 0.0.0.0 --port $BACKEND_PORT &
FASTAPI_PID=$!

# Start React frontend
echo "Starting React frontend..."
cd ../frontend
npm install
PORT=$FRONTEND_PORT HOST=0.0.0.0 REACT_APP_BACKEND_PORT=$BACKEND_PORT npm start &
FRONTEND_PID=$!

echo "All services started!"
echo "Celery Worker PID: $CELERY_PID"
echo "FastAPI PID: $FASTAPI_PID"
echo "Frontend PID: $FRONTEND_PID"
echo ""
echo "=== Access URLs ==="
echo "Frontend: http://localhost:$FRONTEND_PORT (accessible from any IP)"
echo "API Docs: http://localhost:$BACKEND_PORT/docs"
echo ""
echo "=== WSL Network Setup ==="
echo "WSL Internal IP: $(hostname -I | awk '{print $1}')"
echo ""
echo "To access from Windows host network (192.168.18.109):"
echo "Run in Windows PowerShell as Administrator:"
echo "netsh interface portproxy add v4tov4 listenport=$FRONTEND_PORT listenaddress=0.0.0.0 connectport=$FRONTEND_PORT connectaddress=$(hostname -I | awk '{print $1}')"
echo "netsh interface portproxy add v4tov4 listenport=$BACKEND_PORT listenaddress=0.0.0.0 connectport=$BACKEND_PORT connectaddress=$(hostname -I | awk '{print $1}')"
echo ""
echo "=== Configuration ==="
echo "Frontend Port: $FRONTEND_PORT"
echo "Backend Port: $BACKEND_PORT"
echo "Max Concurrent Processing: $MAX_CONCURRENT_PROCESSING"
echo ""
echo "=== To Customize Ports ==="
echo "FRONTEND_PORT=3001 BACKEND_PORT=8001 ./start.sh"
echo "export FRONTEND_PORT=3001 && ./start.sh"

# Wait for any process to exit
wait $CELERY_PID $FASTAPI_PID $FRONTEND_PID