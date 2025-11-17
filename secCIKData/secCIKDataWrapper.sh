#!/bin/bash

# Set the base directory
BASE_DIR="/mnt/vpcStorage/code/secFileMonitor"
SCRIPT_DIR="$BASE_DIR/source"
VENV_DIR="$BASE_DIR"

# Generate timestamp for log file
TIMESTAMP=$(date +"%Y%m%d%H%M%S")
LOG_FILE="$SCRIPT_DIR/logs/secFileMonitorWrapper_${TIMESTAMP}.out"

# Change to the script directory
cd "$SCRIPT_DIR"

# Activate virtual environment and run script
source "$VENV_DIR/bin/activate"
python secFileMonitor.py --run-once > "$LOG_FILE" 2>&1

# Deactivate virtual environment
deactivate
