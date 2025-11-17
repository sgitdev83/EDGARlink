#!/bin/bash
#
# SEC EDGAR Feed Wrapper Script
# Production-ready wrapper script to run the SEC EDGAR Feed Downloader
#
# Author: Your Organization
# Version: 1.0.0
# License: MIT
#
# Usage:
#   ./secEdgarDataWrapper.sh [options]
#
# Examples:
#   ./secEdgarDataWrapper.sh --config config.json
#   ./secEdgarDataWrapper.sh --year-range "2020-2023" --dry-run
#   ./secEdgarDataWrapper.sh --years 5 --verbose
#

set -euo pipefail
IFS=$'\n\t'

# Script metadata
readonly SCRIPT_VERSION="1.0.0"
readonly SCRIPT_NAME_INTERNAL="$(basename "$0")"

# Default configuration
readonly DEFAULT_BASE_DIR="/mnt/vpcStorage/code/secEdgarData"
readonly DEFAULT_SCRIPT_DIR="$DEFAULT_BASE_DIR/source"
readonly DEFAULT_VENV_DIR="$DEFAULT_BASE_DIR"
readonly DEFAULT_PYTHON_SCRIPT="secEdgarData.py"

# Environment configuration (allow override via environment variables)
readonly BASE_DIR="${SEC_EDGAR_BASE_DIR:-$DEFAULT_BASE_DIR}"
readonly SCRIPT_DIR="${SEC_EDGAR_SCRIPT_DIR:-$DEFAULT_SCRIPT_DIR}"
readonly VENV_DIR="${SEC_EDGAR_VENV_DIR:-$DEFAULT_VENV_DIR}"
readonly PYTHON_SCRIPT="${SEC_EDGAR_PYTHON_SCRIPT:-$DEFAULT_PYTHON_SCRIPT}"

# Script state variables
declare -a SCRIPT_ARGS=()
QUIET=false
VERBOSE=false
DRY_RUN=false

# Logging configuration
readonly TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
readonly LOG_DIR="$SCRIPT_DIR/logs"
readonly LOG_FILE="$LOG_DIR/secEdgarData_${TIMESTAMP}.out"
readonly ERROR_LOG="$LOG_DIR/secEdgarData_${TIMESTAMP}.err"

# Terminal colors (only if stdout is a terminal)
if [[ -t 1 ]]; then
    readonly RED='\033[0;31m'
    readonly GREEN='\033[0;32m'
    readonly YELLOW='\033[1;33m'
    readonly BLUE='\033[0;34m'
    readonly NC='\033[0m'
else
    readonly RED=''
    readonly GREEN=''
    readonly YELLOW=''
    readonly BLUE=''
    readonly NC=''
fi

# Signal handling for graceful shutdown
cleanup() {
    local exit_code=$?
    
    if [[ -n "${VIRTUAL_ENV:-}" ]]; then
        log_debug "Deactivating virtual environment..."
        deactivate 2>/dev/null || true
    fi
    
    if [[ $exit_code -ne 0 ]]; then
        log_error "Script interrupted or failed with exit code: $exit_code"
    fi
    
    exit $exit_code
}

trap cleanup EXIT INT TERM

# Logging functions
log_info() {
    if [[ "$QUIET" != true ]]; then
        echo -e "${GREEN}[INFO]${NC} $1" >&2
    fi
    # Only log to file if log directory exists
    if [[ -d "$LOG_DIR" ]]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [INFO] $1" >> "$ERROR_LOG" 2>/dev/null || true
    fi
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1" >&2
    # Only log to file if log directory exists
    if [[ -d "$LOG_DIR" ]]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [ERROR] $1" >> "$ERROR_LOG" 2>/dev/null || true
    fi
}

log_warn() {
    if [[ "$QUIET" != true ]]; then
        echo -e "${YELLOW}[WARN]${NC} $1" >&2
    fi
    # Only log to file if log directory exists
    if [[ -d "$LOG_DIR" ]]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [WARN] $1" >> "$ERROR_LOG" 2>/dev/null || true
    fi
}

log_debug() {
    if [[ "$VERBOSE" == true ]]; then
        echo -e "${BLUE}[DEBUG]${NC} $1" >&2
    fi
    # Only log to file if log directory exists
    if [[ -d "$LOG_DIR" ]]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [DEBUG] $1" >> "$ERROR_LOG" 2>/dev/null || true
    fi
}

# Help function
show_help() {
    cat << 'EOF'
SEC EDGAR Feed Wrapper Script

USAGE:
    ./secEdgarDataWrapper.sh [OPTIONS]

DESCRIPTION:
    Production-ready wrapper script to run the SEC EDGAR Feed Downloader.
    Handles virtual environment activation, logging, and error handling.

OPTIONS:
    -c, --config FILE         Configuration file path
    -d, --data-dir DIR        Data directory override
    -l, --log-dir DIR         Log directory override
    -y, --years N             Number of years back to check (1-30)
    -r, --year-range RANGE    Year range (e.g., "2020-2023" or "2022")
    -f, --force-recheck       Force recheck all files
    -n, --dry-run             Show what would be downloaded
    -q, --quiet               Suppress console output (errors still shown)
    -v, --verbose             Enable debug logging
    -h, --help                Show this help message
    --version                 Show version information

ENVIRONMENT VARIABLES:
    SEC_EDGAR_BASE_DIR        Override base directory
    SEC_EDGAR_SCRIPT_DIR      Override script directory
    SEC_EDGAR_VENV_DIR        Override virtual environment directory
    SEC_EDGAR_PYTHON_SCRIPT   Override Python script name

EXAMPLES:
    # Standard run with config
    ./secEdgarDataWrapper.sh --config config_edgar.json

    # Dry run for testing
    ./secEdgarDataWrapper.sh --year-range "2020-2023" --dry-run

    # Verbose logging for debugging
    ./secEdgarDataWrapper.sh --years 5 --verbose

    # Quiet mode for cron jobs
    ./secEdgarDataWrapper.sh --config config_edgar.json --quiet

EXIT CODES:
    0    Success
    1    General error
    2    Invalid arguments or usage
    3    Environment or setup error
    4    Python script execution error

LOGS:
    Standard output: secEdgarData_TIMESTAMP.out
    Error log:       secEdgarData_TIMESTAMP.err

EOF
}

# Show version information
show_version() {
    echo "$SCRIPT_NAME_INTERNAL version $SCRIPT_VERSION"
    echo "SEC EDGAR Feed Downloader Wrapper"
    echo "Python script: $PYTHON_SCRIPT"
    echo "Base directory: $BASE_DIR"
}

# Validate individual argument
validate_argument() {
    local option="$1"
    local value="${2:-}"
    
    case "$option" in
        --config)
            if [[ ! -f "$value" && ! -f "$SCRIPT_DIR/$value" ]]; then
                log_error "Configuration file not found: $value"
                return 1
            fi
            ;;
        --data-dir|--log-dir)
            if [[ ! -d "$value" ]]; then
                log_debug "Directory will be created: $value"
            fi
            ;;
        --years)
            if ! [[ "$value" =~ ^[0-9]+$ ]] || [[ "$value" -lt 1 ]] || [[ "$value" -gt 30 ]]; then
                log_error "Years must be a number between 1 and 30, got: $value"
                return 1
            fi
            ;;
        --year-range)
            if [[ ! "$value" =~ ^[0-9]{4}(-[0-9]{4})?$ ]]; then
                log_error "Invalid year range format. Use 'YYYY' or 'YYYY-YYYY', got: $value"
                return 1
            fi
            ;;
    esac
    return 0
}

# Validate environment and setup
validate_environment() {
    log_debug "Validating environment..."
    log_debug "Base directory: $BASE_DIR"
    log_debug "Script directory: $SCRIPT_DIR"
    log_debug "Virtual environment: $VENV_DIR"
    log_debug "Python script: $PYTHON_SCRIPT"
    
    # Check script directory
    if [[ ! -d "$SCRIPT_DIR" ]]; then
        log_error "Script directory not found: $SCRIPT_DIR"
        log_error "Please ensure the SEC EDGAR Feed project is properly installed"
        return 3
    fi
    
    # Check Python script
    if [[ ! -f "$SCRIPT_DIR/$PYTHON_SCRIPT" ]]; then
        log_error "Python script not found: $SCRIPT_DIR/$PYTHON_SCRIPT"
        log_error "Please ensure the SEC EDGAR Feed downloader is properly installed"
        return 3
    fi
    
    # Check virtual environment
    if [[ ! -f "$VENV_DIR/bin/activate" ]]; then
        log_error "Virtual environment not found: $VENV_DIR/bin/activate"
        log_error "Please create a Python virtual environment at: $VENV_DIR"
        log_error "Example: python -m venv $VENV_DIR"
        return 3
    fi
    
    log_debug "Environment validation completed successfully"
    return 0
}

# Check for conflicting arguments
validate_argument_conflicts() {
    local has_years=false
    local has_year_range=false
    
    for arg in "${SCRIPT_ARGS[@]}"; do
        case "$arg" in
            --years) has_years=true ;;
            --year-range) has_year_range=true ;;
        esac
    done
    
    if [[ "$has_years" == true && "$has_year_range" == true ]]; then
        log_error "Cannot specify both --years and --year-range options"
        return 2
    fi
    
    return 0
}

# Execute Python script with proper error handling
execute_python_script() {
    local exit_code=0
    
    # Change to script directory for relative path resolution
    if ! cd "$SCRIPT_DIR"; then
        log_error "Failed to change to script directory: $SCRIPT_DIR"
        return 3
    fi
    
    # Activate virtual environment
    log_debug "Activating virtual environment: $VENV_DIR/bin/activate"
    # shellcheck source=/dev/null
    if ! source "$VENV_DIR/bin/activate"; then
        log_error "Failed to activate virtual environment: $VENV_DIR/bin/activate"
        log_error "Please check if the virtual environment is properly configured"
        return 3
    fi
    
    # Verify Python and required modules are available
    if ! python -c "import sys; print(f'Python {sys.version}')" 2>/dev/null; then
        log_error "Python is not available in the virtual environment"
        return 3
    fi
    
    # Build command for logging
    local cmd="python $PYTHON_SCRIPT"
    if [[ ${#SCRIPT_ARGS[@]} -gt 0 ]]; then
        cmd="$cmd ${SCRIPT_ARGS[*]}"
    fi
    
    log_info "Executing: $cmd"
    log_info "Working directory: $SCRIPT_DIR"
    log_info "Log file: $LOG_FILE"
    log_info "Error log: $ERROR_LOG"
    
    # Execute with proper output handling
    if [[ "$QUIET" == true ]]; then
        # Quiet mode: all output to log files
        if [[ ${#SCRIPT_ARGS[@]} -gt 0 ]]; then
            python "$PYTHON_SCRIPT" "${SCRIPT_ARGS[@]}" >"$LOG_FILE" 2>&1
        else
            python "$PYTHON_SCRIPT" >"$LOG_FILE" 2>&1
        fi
        exit_code=$?
    else
        # Normal mode: show output and log it
        if [[ ${#SCRIPT_ARGS[@]} -gt 0 ]]; then
            python "$PYTHON_SCRIPT" "${SCRIPT_ARGS[@]}" 2>&1 | tee "$LOG_FILE"
        else
            python "$PYTHON_SCRIPT" 2>&1 | tee "$LOG_FILE"
        fi
        exit_code=${PIPESTATUS[0]}
    fi
    
    return $exit_code
}

# Main execution function
main() {
    local exit_code=0
    
    # Create log directory first, before any logging
    if ! mkdir -p "$LOG_DIR" 2>/dev/null; then
        echo -e "${RED}[ERROR]${NC} Failed to create log directory: $LOG_DIR" >&2
        echo -e "${RED}[ERROR]${NC} Please check directory permissions" >&2
        return 3
    fi
    
    # Test write permissions
    if ! touch "$LOG_FILE" "$ERROR_LOG" 2>/dev/null; then
        echo -e "${RED}[ERROR]${NC} Cannot write to log directory: $LOG_DIR" >&2
        echo -e "${RED}[ERROR]${NC} Please check directory permissions" >&2
        return 3
    fi
    
    log_info "SEC EDGAR Feed Wrapper v$SCRIPT_VERSION starting..."
    log_debug "Process ID: $"
    log_debug "User: $(whoami)"
    log_debug "Working directory: $(pwd)"
    
    # Validate environment
    if ! validate_environment; then
        return 3
    fi
    
    # Validate argument conflicts
    if ! validate_argument_conflicts; then
        return 2
    fi
    
    # Execute Python script
    if ! execute_python_script; then
        exit_code=$?
        log_error "SEC EDGAR Feed Downloader failed with exit code: $exit_code"
        log_error "Check log files for details:"
        log_error "  Output: $LOG_FILE"
        log_error "  Errors: $ERROR_LOG"
        
        # Show last few lines of output if not in quiet mode
        if [[ "$QUIET" != true && -f "$LOG_FILE" ]]; then
            log_info "Last 5 lines of output:"
            tail -n 5 "$LOG_FILE" 2>/dev/null | sed 's/^/  /' || true
        fi
        
        return 4
    fi
    
    log_info "SEC EDGAR Feed Downloader completed successfully"
    log_info "Output log: $LOG_FILE"
    if [[ "$VERBOSE" == true ]]; then
        log_info "Error log: $ERROR_LOG"
    fi
    
    return 0
}

# Parse command line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -c|--config)
            if [[ -z "${2:-}" ]]; then
                log_error "Option $1 requires an argument"
                exit 2
            fi
            if ! validate_argument "$1" "$2"; then
                exit 2
            fi
            SCRIPT_ARGS+=(--config "$2")
            shift 2
            ;;
        -d|--data-dir)
            if [[ -z "${2:-}" ]]; then
                log_error "Option $1 requires an argument"
                exit 2
            fi
            if ! validate_argument "$1" "$2"; then
                exit 2
            fi
            SCRIPT_ARGS+=(--data-dir "$2")
            shift 2
            ;;
        -l|--log-dir)
            if [[ -z "${2:-}" ]]; then
                log_error "Option $1 requires an argument"
                exit 2
            fi
            if ! validate_argument "$1" "$2"; then
                exit 2
            fi
            SCRIPT_ARGS+=(--log-dir "$2")
            shift 2
            ;;
        -y|--years)
            if [[ -z "${2:-}" ]]; then
                log_error "Option $1 requires an argument"
                exit 2
            fi
            if ! validate_argument "$1" "$2"; then
                exit 2
            fi
            SCRIPT_ARGS+=(--years "$2")
            shift 2
            ;;
        -r|--year-range)
            if [[ -z "${2:-}" ]]; then
                log_error "Option $1 requires an argument"
                exit 2
            fi
            if ! validate_argument "$1" "$2"; then
                exit 2
            fi
            SCRIPT_ARGS+=(--year-range "$2")
            shift 2
            ;;
        -f|--force-recheck)
            SCRIPT_ARGS+=(--force-recheck)
            shift
            ;;
        -n|--dry-run)
            DRY_RUN=true
            SCRIPT_ARGS+=(--dry-run)
            shift
            ;;
        -q|--quiet)
            QUIET=true
            SCRIPT_ARGS+=(--quiet)
            shift
            ;;
        -v|--verbose)
            VERBOSE=true
            SCRIPT_ARGS+=(--log-level DEBUG)
            shift
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        --version)
            show_version
            exit 0
            ;;
        --)
            shift
            break
            ;;
        -*)
            log_error "Unknown option: $1"
            log_error "Use --help for usage information"
            exit 2
            ;;
        *)
            log_error "Unexpected argument: $1"
            log_error "Use --help for usage information"
            exit 2
            ;;
    esac
done

# Handle any remaining arguments
if [[ $# -gt 0 ]]; then
    log_error "Unexpected arguments: $*"
    log_error "Use --help for usage information"
    exit 2
fi

# Execute main function
main
exit $?
