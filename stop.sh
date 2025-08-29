#!/bin/bash

echo "Stopping Paper2Code Service..."

# Kill all related processes
pkill -f "celery -A tasks"
pkill -f "uvicorn main:app"
pkill -f "react-scripts start"

echo "All services stopped."