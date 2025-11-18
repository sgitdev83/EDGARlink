#!/usr/bin/env python3
"""
SEC EDGAR Feed Downloader
A production-ready script to download files from SEC EDGAR feed with hierarchical directory traversal.
Handles the structure: Feed/YEAR/QTR/daily_files.tar.gz

Usage:
    python secEdgarData.py
    python secEdgarData.py --config config_edgar.json
    python secEdgarData.py --year-range "2020-2023"

Cron entry: 30 0 * * * /usr/bin/python3 /mnt/vpcStorage/code/secEdgarFeed/source/secEdgarData.py --config config_edgar.json

Copyright © 2025 Ramanjit Parmar. All rights reserved.
PROPRIETARY AND CONFIDENTIAL - Authorized Use Only
"""

import os
import sys
import json
import logging
import argparse
import requests
import shutil
import smtplib
import base64
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from typing import Dict, Optional, Tuple, List
import time
import hashlib
import signal
import threading
from logging.handlers import RotatingFileHandler
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

# Import database tracking modules
sys.path.insert(0, str(Path(__file__).parent.parent))
from common.db_config import get_db_connection
from common.job_tracker import JobTracker

# Script metadata
__version__ = "1.0.0"
__author__ = "Your Organization"

# Default values for optional configuration fields
DEFAULT_OPTIONAL_CONFIG = {
    "request_delay": 0.1,
    "chunk_size": 8192,
    "years_to_check": 2,
    "max_retries": 3,
    "retry_delay": 5,
    "log_max_bytes": 10485760,  # 10MB
    "log_backup_count": 5,
    "file_extensions": [".tar.gz", ".nc.tar.gz", ".gz", ".zip"],
    "min_disk_space_mb": 5000,  # 5GB minimum for EDGAR files
    "min_disk_space_percent": 10,
    "alert_failure_threshold": 10,
    "allowed_domains": ["www.sec.gov", "data.sec.gov"]
}

# Global flag for graceful shutdown
shutdown_requested = False


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    """Derive encryption key from passphrase using PBKDF2."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode()))


def encrypt_password(password: str, passphrase: str) -> str:
    """
    Encrypt password using Fernet symmetric encryption.

    Args:
        password: Plain text password to encrypt
        passphrase: Passphrase to derive encryption key from

    Returns:
        Base64 encoded string: salt:encrypted_password
    """
    # Generate random salt
    salt = os.urandom(16)

    # Derive key from passphrase
    key = _derive_key(passphrase, salt)

    # Encrypt password
    f = Fernet(key)
    encrypted = f.encrypt(password.encode())

    # Combine salt and encrypted password
    result = base64.b64encode(salt + encrypted).decode()

    return result


def decrypt_password(encrypted_password: str, passphrase: str) -> str:
    """
    Decrypt password using Fernet symmetric encryption.

    Args:
        encrypted_password: Base64 encoded encrypted password with salt
        passphrase: Passphrase used to derive encryption key

    Returns:
        Decrypted plain text password
    """
    try:
        # Decode the base64 string
        data = base64.b64decode(encrypted_password.encode())

        # Extract salt and encrypted password
        salt = data[:16]
        encrypted = data[16:]

        # Derive key from passphrase
        key = _derive_key(passphrase, salt)

        # Decrypt password
        f = Fernet(key)
        decrypted = f.decrypt(encrypted).decode()

        return decrypted
    except Exception as e:
        raise ValueError(f"Failed to decrypt password: {e}")


class ValidationError(Exception):
    """Custom exception for validation errors."""
    pass


class DownloadError(Exception):
    """Custom exception for download errors."""
    pass


def signal_handler(signum, frame):
    """Handle shutdown signals gracefully."""
    global shutdown_requested
    shutdown_requested = True
    print(f"\nReceived signal {signum}. Initiating graceful shutdown...")


def validate_config(config: Dict) -> None:
    """Validate configuration parameters."""
    required_fields = ["base_dir", "data_dir", "user_agent"]

    for field in required_fields:
        if not config.get(field):
            raise ValidationError(f"Required configuration field '{field}' is missing or empty")

    # Validate user agent contains email
    if "@" not in config["user_agent"]:
        raise ValidationError("user_agent must contain a valid email address for SEC compliance")

    # Validate numeric fields
    numeric_fields = {
        "request_delay": (0.01, 10.0),
        "timeout": (1, 300),
        "chunk_size": (1024, 1048576),
        "years_to_check": (1, 50),
        "max_retries": (1, 10),
        "retry_delay": (1, 60)
    }

    for field, (min_val, max_val) in numeric_fields.items():
        value = config.get(field)
        if value is not None and not (min_val <= value <= max_val):
            raise ValidationError(f"{field} must be between {min_val} and {max_val}")


def load_config(config_path: str) -> Dict:
    """Load and validate configuration from file (required)."""
    config_file = Path(config_path)

    if not config_file.exists():
        raise ValidationError(f"Configuration file not found: {config_path}")

    try:
        with open(config_file, 'r') as f:
            config = json.load(f)
            print(f"Loaded configuration from {config_path}")
    except json.JSONDecodeError as e:
        raise ValidationError(f"Invalid JSON in config file {config_path}: {e}")
    except IOError as e:
        raise ValidationError(f"Could not read config file {config_path}: {e}")

    # Merge with optional defaults
    for key, value in DEFAULT_OPTIONAL_CONFIG.items():
        if key not in config:
            config[key] = value

    # Validate configuration
    validate_config(config)
    return config


def setup_logging(log_dir: str, log_level: str = "INFO", config: Dict = None) -> logging.Logger:
    """Setup production-ready logging with rotation."""
    if config is None:
        config = DEFAULT_OPTIONAL_CONFIG

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    log_file = log_path / "sec_edgar_downloader.log"

    # Create logger
    logger = logging.getLogger(__name__)
    logger.setLevel(getattr(logging, log_level.upper()))

    # Remove existing handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)

    # Create formatters
    detailed_formatter = logging.Formatter(
        '%(asctime)s - %(funcName)s - %(levelname)s - %(message)s'
    )
    simple_formatter = logging.Formatter(
        '%(asctime)s - %(funcName)s - %(levelname)s - %(message)s'
    )

    # File handler with rotation
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=config.get("log_max_bytes", DEFAULT_OPTIONAL_CONFIG["log_max_bytes"]),
        backupCount=config.get("log_backup_count", DEFAULT_OPTIONAL_CONFIG["log_backup_count"])
    )
    file_handler.setFormatter(detailed_formatter)
    file_handler.setLevel(logging.DEBUG)

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(simple_formatter)
    console_handler.setLevel(getattr(logging, log_level.upper()))

    # Add handlers
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    logger.info(f"Logging initialized. Log file: {log_file}")
    logger.info(f"Log level: {log_level}, Max log size: {config.get('log_max_bytes', DEFAULT_OPTIONAL_CONFIG['log_max_bytes'])} bytes")

    return logger


def parse_arguments():
    """Parse and validate command line arguments."""
    parser = argparse.ArgumentParser(
        description="SEC EDGAR Feed Downloader",
        epilog="""
Examples:
  %(prog)s --config config_edgar.json
  %(prog)s --year-range "2020-2023" --dry-run
  %(prog)s --years 5 --log-level DEBUG
        """,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", "-c", help="Path to configuration JSON file (required for most operations)")
    parser.add_argument("--data-dir", "-d", help="Directory to store downloaded files")
    parser.add_argument("--log-dir", "-l", help="Directory to store log files")
    parser.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"],
                        default="INFO", help="Set the logging level")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show what would be downloaded without actually downloading")
    parser.add_argument("--years", type=int, help="Number of years back to check (default: 2)")
    parser.add_argument("--year-range", help="Specific year range to process (e.g., '2020-2023' or '2022')")
    parser.add_argument("--force-recheck", action="store_true",
                        help="Force recheck of all files regardless of metadata")
    parser.add_argument("--quiet", "-q", action="store_true", help="Suppress console output")
    parser.add_argument("--health-check", action="store_true", help="Run health check and exit")
    parser.add_argument("--health-check-json", action="store_true", help="Run health check with JSON output")
    parser.add_argument("--encrypt-password", action="store_true",
                        help="Encrypt a password for use in config file")

    return parser.parse_args()


class SECDownloader:
    """Production-ready SEC EDGAR Feed downloader with comprehensive error handling."""

    def __init__(self, config: Dict):
        self.config = config
        self.base_url = config["base_dir"]  # Base URL for SEC EDGAR feed
        self.data_dir = Path(config["data_dir"])
        self.download_dir = self.data_dir / "files"
        self.metadata_file = self.data_dir / "metadata" / "download_metadata.json"
        self.logger = None
        self._lock = threading.Lock()

        # Statistics for monitoring
        self.stats = {
            "downloads_attempted": 0,
            "downloads_successful": 0,
            "downloads_failed": 0,
            "downloads_skipped": 0,
            "total_bytes_downloaded": 0,
            "start_time": None,
            "end_time": None
        }

        # Create directories with proper permissions
        self._create_directories()

        # Load metadata and setup session
        self.metadata = self._load_metadata()
        self._setup_session()

        # Setup database connection and job tracker (will be None if disabled)
        self.db_conn = None
        self.job_tracker = None

    def set_logger(self, logger: logging.Logger):
        """Set the logger for this instance."""
        self.logger = logger

        # Setup database tracking after logger is available
        self.db_conn = get_db_connection(self.config, self.logger)
        self.job_tracker = JobTracker(self.db_conn, self.logger)

    def _create_directories(self):
        """Create required directories with proper error handling."""
        try:
            self.download_dir.mkdir(parents=True, exist_ok=True, mode=0o755)
            self.metadata_file.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        except OSError as e:
            raise ValidationError(f"Could not create directories: {e}")

    def _setup_session(self):
        """Setup HTTP session with proper headers and retry configuration."""
        self.session = requests.Session()

        # Setup retry strategy
        from urllib3.util.retry import Retry
        from requests.adapters import HTTPAdapter

        retry_strategy = Retry(
            total=self.config["max_retries"],
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

        # Set headers
        self.session.headers.update({
            'User-Agent': self.config["user_agent"],
            'Accept': '*/*',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        })

    def _load_metadata(self) -> Dict:
        """Load metadata from JSON file with proper error handling."""
        if not self.metadata_file.exists():
            return {}

        try:
            with open(self.metadata_file, 'r') as f:
                metadata = json.load(f)
                if not isinstance(metadata, dict):
                    raise ValidationError("Metadata file contains invalid format")
                return metadata
        except json.JSONDecodeError as e:
            if self.logger:
                self.logger.warning(f"Corrupted metadata file, starting fresh: {e}")
            else:
                print(f"Warning: Corrupted metadata file, starting fresh: {e}")
            # Backup corrupted file
            backup_path = self.metadata_file.with_suffix('.json.backup')
            try:
                self.metadata_file.rename(backup_path)
                if self.logger:
                    self.logger.info(f"Backed up corrupted metadata to {backup_path}")
            except OSError:
                pass
            return {}
        except IOError as e:
            if self.logger:
                self.logger.error(f"Could not read metadata file: {e}")
            return {}

    def _save_metadata(self):
        """Save metadata to JSON file with atomic write and backup."""
        with self._lock:
            temp_file = self.metadata_file.with_suffix('.json.tmp')
            backup_file = self.metadata_file.with_suffix('.json.backup')

            try:
                # Write to temporary file first
                with open(temp_file, 'w') as f:
                    json.dump(self.metadata, f, indent=2, default=str, sort_keys=True)

                # Create backup of current file if it exists
                if self.metadata_file.exists():
                    self.metadata_file.replace(backup_file)

                # Atomically replace with new file
                temp_file.replace(self.metadata_file)

                if self.logger:
                    self.logger.debug("Metadata saved successfully")

            except IOError as e:
                self._log_error(f"Could not save metadata file: {e}")
                # Clean up temp file
                if temp_file.exists():
                    temp_file.unlink()
                raise DownloadError(f"Failed to save metadata: {e}")

    def _log_info(self, message: str):
        """Thread-safe info logging."""
        if self.logger:
            self.logger.info(message)
        else:
            print(f"INFO: {message}")

    def _log_error(self, message: str):
        """Thread-safe error logging."""
        if self.logger:
            self.logger.error(message)
        else:
            print(f"ERROR: {message}")

    def _log_warning(self, message: str):
        """Thread-safe warning logging."""
        if self.logger:
            self.logger.warning(message)
        else:
            print(f"WARNING: {message}")

    def _log_debug(self, message: str):
        """Thread-safe debug logging."""
        if self.logger:
            self.logger.debug(message)

    def _get_file_hash(self, file_path: Path) -> Optional[str]:
        """Calculate SHA-256 hash of a file with error handling."""
        try:
            hash_sha256 = hashlib.sha256()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_sha256.update(chunk)
            return hash_sha256.hexdigest()
        except (IOError, OSError) as e:
            self._log_error(f"Could not calculate hash for {file_path}: {e}")
            return None

    def _get_remote_file_info(self, url: str) -> Optional[Dict]:
        """Get remote file information with comprehensive error handling."""
        for attempt in range(self.config["max_retries"]):
            try:
                response = self.session.head(url, timeout=self.config["timeout"])
                if response.status_code == 200:
                    return {
                        'last_modified': response.headers.get('Last-Modified'),
                        'content_length': response.headers.get('Content-Length'),
                        'etag': response.headers.get('ETag')
                    }
                elif response.status_code == 404:
                    self._log_debug(f"File not found: {url}")
                    return None
                else:
                    self._log_warning(f"HEAD request failed for {url}: HTTP {response.status_code}")
                    if attempt < self.config["max_retries"] - 1:
                        time.sleep(self.config["retry_delay"])
                        continue

            except requests.RequestException as e:
                self._log_error(f"Error getting file info for {url} (attempt {attempt + 1}): {e}")
                if attempt < self.config["max_retries"] - 1:
                    time.sleep(self.config["retry_delay"])
                    continue

        return None

    def _download_file(self, url: str, local_path: Path, dry_run: bool = False) -> bool:
        """Download a file with comprehensive error handling and progress tracking."""
        if dry_run:
            self._log_info(f"DRY RUN: Would download {url}")
            return True

        if shutdown_requested:
            self._log_info("Shutdown requested, skipping download")
            return False

        for attempt in range(self.config["max_retries"]):
            try:
                self._log_info(f"Downloading {url} (attempt {attempt + 1})")

                response = self.session.get(url, timeout=self.config["timeout"], stream=True)
                response.raise_for_status()

                # Create directory
                local_path.parent.mkdir(parents=True, exist_ok=True)

                # Download with progress tracking
                total_size = int(response.headers.get('content-length', 0))

                # Check file size limit (default 500MB for EDGAR files which can be large)
                max_size_mb = self.config.get("max_file_size_mb", 500)
                max_size_bytes = max_size_mb * 1024 * 1024
                if total_size > max_size_bytes:
                    raise DownloadError(
                        f"File too large: {total_size:,} bytes "
                        f"(max allowed: {max_size_bytes:,} bytes)"
                    )

                downloaded = 0
                last_logged = 0

                with open(local_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=self.config["chunk_size"]):
                        if shutdown_requested:
                            self._log_info("Shutdown requested during download")
                            return False

                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)

                            # Log progress for large files (every 10MB)
                            if total_size > 0 and (downloaded - last_logged) >= (10 * 1024 * 1024):
                                progress = (downloaded / total_size) * 100
                                self._log_debug(f"Download progress: {progress:.1f}%")
                                last_logged = downloaded

                # Verify download
                if total_size > 0 and downloaded != total_size:
                    raise DownloadError(f"Incomplete download: {downloaded}/{total_size} bytes")

                # Set secure file permissions (rw-r-----)
                os.chmod(local_path, 0o640)

                self._log_info(f"Successfully downloaded {local_path.name} ({downloaded:,} bytes)")
                return True

            except (requests.RequestException, IOError, DownloadError) as e:
                self._log_error(f"Download failed for {url} (attempt {attempt + 1}): {e}")

                # Clean up partial file
                if local_path.exists():
                    try:
                        local_path.unlink()
                    except OSError:
                        pass

                if attempt < self.config["max_retries"] - 1:
                    time.sleep(self.config["retry_delay"])
                    continue

        return False

    def _get_versioned_filename(self, original_name: str, version: int) -> str:
        """Generate versioned filename."""
        name = Path(original_name)
        return f"{name.stem}_v{version}{name.suffix}"

    def _should_download(self, url: str, file_key: str, force_recheck: bool = False) -> Tuple[bool, str]:
        """Determine if file should be downloaded with comprehensive checking."""
        remote_info = self._get_remote_file_info(url)
        if not remote_info:
            return False, Path(file_key).name

        filename = Path(file_key).name

        # Check metadata
        if file_key not in self.metadata or force_recheck:
            action = "Forcing recheck of" if force_recheck else "New file detected:"
            self._log_info(f"{action} {file_key}")
            return True, filename

        file_metadata = self.metadata[file_key]

        # Compare modification times
        remote_modified = remote_info.get('last_modified')
        stored_modified = file_metadata.get('last_modified')

        if remote_modified and stored_modified != remote_modified:
            self._log_info(f"File modified: {file_key}")
            version = file_metadata.get('version', 0) + 1
            return True, self._get_versioned_filename(filename, version)

        # Fallback to ETag comparison
        remote_etag = remote_info.get('etag')
        stored_etag = file_metadata.get('etag')

        if remote_etag and stored_etag and remote_etag != stored_etag:
            self._log_info(f"ETag changed for {file_key}")
            version = file_metadata.get('version', 0) + 1
            return True, self._get_versioned_filename(filename, version)

        # Check file existence
        local_path = Path(file_metadata.get('local_path', ''))
        if not local_path.exists():
            self._log_info(f"Local file missing, re-downloading: {file_key}")
            return True, filename

        self._log_debug(f"File up to date: {file_key}")
        return False, filename

    def _parse_directory_listing(self, html_content: str) -> List[str]:
        """Parse HTML directory listing with improved robustness."""
        links = []

        for line in html_content.split('\n'):
            line = line.strip()
            if 'href="' not in line:
                continue

            start = line.find('href="') + 6
            end = line.find('"', start)

            if start <= 6 or end <= start:
                continue

            link = line[start:end]

            # Filter valid links
            if (not link.startswith(('../', '/', 'http', 'mailto:')) and
                    link not in ('.', '') and
                    '?' not in link):
                links.append(link)

        return sorted(set(links))  # Remove duplicates and sort

    def _is_downloadable_file(self, filename: str) -> bool:
        """Check if filename has a downloadable extension."""
        filename_lower = filename.lower()
        return any(filename_lower.endswith(ext) for ext in self.config["file_extensions"])

    def _parse_year_range(self, year_range: str) -> List[str]:
        """Parse year range with comprehensive validation."""
        try:
            year_range = year_range.strip()
            current_year = datetime.now().year

            if '-' in year_range:
                parts = year_range.split('-')
                if len(parts) != 2:
                    raise ValueError("Range must have exactly two years separated by '-'")

                start_year = int(parts[0].strip())
                end_year = int(parts[1].strip())

                # Swap if reversed
                if start_year > end_year:
                    start_year, end_year = end_year, start_year

                # Validate reasonable range
                if start_year < 1994:
                    raise ValueError("EDGAR data is only available from 1994 onwards")
                if end_year > current_year + 1:
                    raise ValueError(f"End year cannot be more than {current_year + 1}")
                if end_year - start_year > 30:
                    raise ValueError("Year range cannot exceed 30 years")

                years = [str(year) for year in range(start_year, end_year + 1)]
            else:
                year = int(year_range)
                if year < 1994 or year > current_year + 1:
                    raise ValueError(f"Year must be between 1994 and {current_year + 1}")
                years = [str(year)]

            self._log_info(f"Parsed year range '{year_range}' to: {', '.join(years)}")
            return years

        except (ValueError, AttributeError) as e:
            raise ValidationError(f"Invalid year range '{year_range}': {e}")

    def _get_years_to_process(self, years_back: Optional[int] = None,
                              year_range: Optional[str] = None) -> List[str]:
        """Get list of years to process with validation."""
        if year_range:
            return self._parse_year_range(year_range)

        current_year = datetime.now().year
        years_to_check = years_back or self.config["years_to_check"]

        # Validate years_back
        if years_to_check < 1 or years_to_check > 30:
            raise ValidationError("years_to_check must be between 1 and 30")

        years = [str(current_year - i) for i in range(years_to_check)]

        self._log_info(f"Will process years: {', '.join(years)}")
        return years

    def _get_quarters(self) -> List[str]:
        """Get list of quarters to check."""
        return ["QTR1", "QTR2", "QTR3", "QTR4"]

    def _get_local_file_path(self, year: str, quarter: str, filename: str) -> Path:
        """Generate local file path maintaining directory structure."""
        return self.download_dir / year / quarter / filename

    def _process_quarter(self, year: str, quarter: str, quarter_url: str,
                         dry_run: bool, force_recheck: bool) -> Tuple[int, int]:
        """Process a single quarter with comprehensive error handling."""
        if shutdown_requested:
            return 0, 0

        try:
            self._log_debug(f"Fetching directory listing for {year}/{quarter}")
            response = self.session.get(quarter_url, timeout=self.config["timeout"])

            if response.status_code == 404:
                self._log_debug(f"Quarter {year}/{quarter} not available (HTTP 404)")
                return 0, 0
            elif response.status_code != 200:
                self._log_warning(f"Quarter {year}/{quarter} returned HTTP {response.status_code}")
                return 0, 0

            # Parse files
            files = self._parse_directory_listing(response.text)
            downloadable_files = [f for f in files if self._is_downloadable_file(f)]

            if not downloadable_files:
                self._log_debug(f"No downloadable files in {year}/{quarter}")
                return 0, 0

            self._log_info(f"Found {len(downloadable_files)} downloadable files in {year}/{quarter}")

            downloaded_count = 0
            skipped_count = 0

            for filename in downloadable_files:
                if shutdown_requested:
                    self._log_info("Shutdown requested, stopping quarter processing")
                    break

                file_url = urljoin(quarter_url, filename)
                file_key = f"{year}/{quarter}/{filename}"

                # Check if we should download
                should_download, local_filename = self._should_download(file_url, file_key, force_recheck)

                if should_download:
                    local_path = self._get_local_file_path(year, quarter, local_filename)

                    if self._download_file(file_url, local_path, dry_run):
                        if not dry_run and not shutdown_requested:
                            self._update_metadata(file_key, filename, local_filename, local_path,
                                                  year, quarter, file_url)
                        downloaded_count += 1
                    else:
                        self._log_error(f"Failed to download {file_key}")
                else:
                    skipped_count += 1

                # Rate limiting
                if not dry_run and not shutdown_requested:
                    time.sleep(self.config["request_delay"])

            return downloaded_count, skipped_count

        except requests.RequestException as e:
            self._log_error(f"Network error processing {year}/{quarter}: {e}")
            return 0, 0
        except Exception as e:
            self._log_error(f"Unexpected error processing {year}/{quarter}: {e}")
            return 0, 0

    def _update_metadata(self, file_key: str, filename: str, local_filename: str,
                         local_path: Path, year: str, quarter: str, file_url: str):
        """Update metadata for a downloaded file."""
        try:
            remote_info = self._get_remote_file_info(file_url)
            file_hash = self._get_file_hash(local_path)

            # Determine version
            version = 1
            if file_key in self.metadata:
                if local_filename != filename:
                    version = self.metadata[file_key].get('version', 0) + 1
                else:
                    version = self.metadata[file_key].get('version', 1)

            self.metadata[file_key] = {
                'original_filename': filename,
                'local_filename': local_filename,
                'local_path': str(local_path),
                'year': year,
                'quarter': quarter,
                'download_date': datetime.now().isoformat(),
                'last_modified': remote_info.get('last_modified') if remote_info else None,
                'etag': remote_info.get('etag') if remote_info else None,
                'content_length': remote_info.get('content_length') if remote_info else None,
                'file_hash': file_hash,
                'version': version,
                'url': file_url,
                'downloader_version': __version__
            }

        except Exception as e:
            self._log_error(f"Error updating metadata for {file_key}: {e}")

    def _check_disk_space(self) -> Tuple[bool, str]:
        """Check if sufficient disk space is available."""
        try:
            usage = shutil.disk_usage(self.data_dir)
            free_bytes = usage.free
            free_mb = free_bytes / (1024 * 1024)
            free_percent = (free_bytes / usage.total) * 100

            # Check absolute minimum
            min_mb = self.config.get("min_disk_space_mb", 5000)  # Default 5GB
            if free_mb < min_mb:
                return False, f"Insufficient disk space: {free_mb:.2f}MB free, need {min_mb}MB"

            # Check percentage minimum
            min_percent = self.config.get("min_disk_space_percent", 10)  # Default 10%
            if free_percent < min_percent:
                return False, f"Insufficient disk space: {free_percent:.2f}% free, need {min_percent}%"

            self._log_info(f"Disk space OK: {free_mb:.2f}MB ({free_percent:.2f}%) free")
            return True, f"Sufficient disk space: {free_mb:.2f}MB available"

        except Exception as e:
            self._log_error(f"Could not check disk space: {e}")
            return True, "Disk space check failed, proceeding anyway"

    def _send_alert(self, subject: str, message: str):
        """Send email alert on failures."""
        email_config = self.config.get("email_alerts")
        if not email_config or not email_config.get("enabled"):
            return

        try:
            msg = MIMEMultipart()
            msg['From'] = email_config["from_address"]
            msg['To'] = ", ".join(email_config["to_addresses"])
            msg['Subject'] = f"[SEC EDGAR Downloader] {subject}"

            msg.attach(MIMEText(message, 'plain'))

            server = smtplib.SMTP(
                email_config["smtp_host"],
                email_config.get("smtp_port", 587),
                timeout=30
            )
            server.starttls()

            if email_config.get("smtp_username"):
                # Get password from config
                smtp_password = email_config.get("smtp_password", "")

                # Check if password is encrypted
                if email_config.get("smtp_password_encrypted", False):
                    # Get encryption passphrase from environment variable
                    passphrase = os.getenv('SMTP_ENCRYPTION_KEY')
                    if not passphrase:
                        raise ValueError(
                            "SMTP password is encrypted but SMTP_ENCRYPTION_KEY "
                            "environment variable not set"
                        )
                    try:
                        smtp_password = decrypt_password(smtp_password, passphrase)
                    except Exception as e:
                        self._log_error(f"Failed to decrypt SMTP password: {e}")
                        return

                server.login(email_config["smtp_username"], smtp_password)

            server.send_message(msg)
            server.quit()

            self._log_info(f"Alert email sent: {subject}")

        except Exception as e:
            self._log_error(f"Failed to send email alert: {e}")

    def health_check(self, json_output: bool = False) -> Tuple[bool, Dict]:
        """
        Perform health check.

        Args:
            json_output: Return JSON format

        Returns:
            Tuple of (is_healthy, status_dict)
        """
        status = {
            "timestamp": datetime.now().isoformat(),
            "version": __version__,
            "status": "healthy",
            "checks": {}
        }

        # Check directories
        status["checks"]["directories"] = {
            "data_dir": self.data_dir.exists(),
            "download_dir": self.download_dir.exists(),
            "metadata_dir": self.metadata_file.parent.exists()
        }

        # Check disk space
        space_ok, space_msg = self._check_disk_space()
        status["checks"]["disk_space"] = {
            "ok": space_ok,
            "message": space_msg
        }

        # Check metadata
        status["checks"]["metadata"] = {
            "exists": self.metadata_file.exists(),
            "entries": len(self.metadata)
        }

        # Check network connectivity
        try:
            response = self.session.head("https://www.sec.gov", timeout=5)
            status["checks"]["sec_connectivity"] = {
                "ok": response.status_code == 200,
                "status_code": response.status_code
            }
        except Exception as e:
            status["checks"]["sec_connectivity"] = {
                "ok": False,
                "error": str(e)
            }

        # Determine overall health
        is_healthy = all([
            all(status["checks"]["directories"].values()),
            status["checks"]["disk_space"]["ok"],
            status["checks"]["sec_connectivity"]["ok"]
        ])

        status["status"] = "healthy" if is_healthy else "unhealthy"

        if json_output:
            print(json.dumps(status, indent=2))

        return is_healthy, status

    def download_feed(self, dry_run: bool = False, force_recheck: bool = False,
                      years_back: Optional[int] = None, year_range: Optional[str] = None):
        """Main method to download files from SEC EDGAR feed."""
        self.stats["start_time"] = datetime.now()
        self._log_info("="*80)
        self._log_info(f"Starting SEC EDGAR feed download - Version {__version__}")
        self._log_info("="*80)

        if dry_run:
            self._log_info("DRY RUN MODE - No files will be downloaded")

        # Start job tracking
        years_list = self._get_years_to_process(years_back, year_range)
        job_data = self.job_tracker.start_job(
            name="SEC EDGAR Feed Download",
            triggered_by=self.config.get("triggered_by", "manual"),
            tags=["sec", "edgar", "feed"] + [f"year-{y}" for y in years_list],
            priority=5
        ) if self.job_tracker else None
        job_id = job_data['id'] if job_data else None

        # Check disk space first
        space_ok, space_msg = self._check_disk_space()
        if not space_ok:
            self._log_error(space_msg)
            self._send_alert("Disk Space Error", space_msg)
            if job_id:
                self.job_tracker.complete_job(job_id, 'failed', error_message=space_msg)
            return False

        try:
            years = years_list
            quarters = self._get_quarters()

            total_downloaded = 0
            total_skipped = 0
            errors = 0
            total_quarters = len(years) * len(quarters)
            processed_quarters = 0

            for year in years:
                if shutdown_requested:
                    self._log_info("Shutdown requested, stopping year processing")
                    if job_id:
                        self.job_tracker.complete_job(job_id, 'cancelled', error_message="Shutdown requested")
                    break

                self._log_info(f"Processing year: {year}")
                year_url = urljoin(self.base_url + "/", f"{year}/")

                # Check year availability
                try:
                    year_response = self.session.get(year_url, timeout=self.config["timeout"])
                    if year_response.status_code != 200:
                        self._log_warning(f"Year {year} not available (HTTP {year_response.status_code})")
                        errors += 1
                        continue
                except requests.RequestException as e:
                    self._log_error(f"Error accessing year {year}: {e}")
                    errors += 1
                    continue

                for quarter in quarters:
                    if shutdown_requested:
                        break

                    self._log_info(f"Processing {year}/{quarter}")
                    quarter_url = urljoin(year_url, f"{quarter}/")

                    downloaded_count, skipped_count = self._process_quarter(
                        year, quarter, quarter_url, dry_run, force_recheck
                    )

                    total_downloaded += downloaded_count
                    total_skipped += skipped_count
                    processed_quarters += 1

                    # Update progress
                    if job_id and total_quarters > 0:
                        progress = (processed_quarters / total_quarters) * 100.0
                        self.job_tracker.update_progress(job_id, progress, 'running')

                    action = "Would download" if dry_run else "Downloaded"
                    self._log_info(f"{year}/{quarter} complete. {action}: {downloaded_count}, Skipped: {skipped_count}")

            # Save metadata
            if not dry_run and not shutdown_requested:
                self._save_metadata()
                self._log_info("Metadata saved successfully")

            # Calculate final statistics
            self.stats["end_time"] = datetime.now()
            self.stats["downloads_successful"] = total_downloaded
            self.stats["downloads_skipped"] = total_skipped
            self.stats["downloads_failed"] = errors
            duration = (self.stats["end_time"] - self.stats["start_time"]).total_seconds()

            # Final summary
            action = "Would download" if dry_run else "Downloaded"
            self._log_info("="*80)
            self._log_info("Download Summary:")
            self._log_info(f"  Total {action}: {total_downloaded}")
            self._log_info(f"  Total Skipped: {total_skipped}")
            self._log_info(f"  Errors: {errors}")
            self._log_info(f"  Total bytes: {self.stats['total_bytes_downloaded']:,}")
            self._log_info(f"  Duration: {duration:.2f} seconds")
            self._log_info("="*80)

            # Send alert if errors exceed threshold
            error_message = None
            if errors > 0 and not dry_run:
                total_attempts = total_downloaded + errors
                if total_attempts > 0:
                    failure_rate = (errors / total_attempts) * 100
                    alert_threshold = self.config.get("alert_failure_threshold", 10)

                    if failure_rate >= alert_threshold:
                        subject = f"SEC EDGAR Download Failures: {errors} errors"
                        message = f"""
Download completed with failures:

Total downloaded: {total_downloaded}
Total skipped: {total_skipped}
Errors: {errors}
Failure rate: {failure_rate:.1f}%
Duration: {duration:.2f} seconds

Please check logs for details.
"""
                        self._send_alert(subject, message)
                        error_message = f"{errors} errors occurred (failure rate: {failure_rate:.1f}%)"

            # Complete job tracking
            if job_id and not dry_run:
                if shutdown_requested:
                    self.job_tracker.complete_job(job_id, 'cancelled', error_message="Shutdown requested")
                elif errors == 0:
                    self.job_tracker.complete_job(job_id, 'success')
                else:
                    self.job_tracker.complete_job(job_id, 'failed', error_message=error_message)

            if shutdown_requested:
                self._log_info("Download interrupted by shutdown request")
                return False

            return errors == 0

        except Exception as e:
            self._log_error(f"Fatal error during download: {e}")
            if job_id:
                self.job_tracker.complete_job(job_id, 'failed', error_message=str(e), error_details=str(e))
            raise

    def cleanup(self):
        """Cleanup resources on exit."""
        try:
            if hasattr(self, 'session'):
                self.session.close()
                if self.logger:
                    self.logger.debug("HTTP session closed")
            if hasattr(self, 'job_tracker') and self.job_tracker:
                self.job_tracker.close()
        except Exception as e:
            if self.logger:
                self.logger.error(f"Error during cleanup: {e}")


def main():
    """Main function with comprehensive error handling."""
    # Setup signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        # Parse arguments
        args = parse_arguments()

        # Handle password encryption utility
        if args.encrypt_password:
            import getpass
            print("Password Encryption Utility")
            print("=" * 40)
            password = getpass.getpass("Enter password to encrypt: ")
            password_confirm = getpass.getpass("Confirm password: ")

            if password != password_confirm:
                print("ERROR: Passwords do not match")
                sys.exit(1)

            passphrase = getpass.getpass("Enter encryption passphrase: ")
            passphrase_confirm = getpass.getpass("Confirm passphrase: ")

            if passphrase != passphrase_confirm:
                print("ERROR: Passphrases do not match")
                sys.exit(1)

            try:
                encrypted = encrypt_password(password, passphrase)
                print("\n" + "=" * 40)
                print("Encrypted password:")
                print(encrypted)
                print("\nAdd to your config file:")
                print(f'  "smtp_password": "{encrypted}",')
                print('  "smtp_password_encrypted": true')
                print("\nSet environment variable before running:")
                print(f"  export SMTP_ENCRYPTION_KEY='{passphrase}'")
                print("=" * 40)
                sys.exit(0)
            except Exception as e:
                print(f"ERROR: Failed to encrypt password: {e}")
                sys.exit(1)

        # Validate conflicting arguments
        if args.years and args.year_range:
            print("ERROR: Cannot specify both --years and --year-range. Choose one.")
            sys.exit(1)

        # Load configuration (skip for --encrypt-password)
        if not args.config:
            print("ERROR: --config is required for this operation")
            sys.exit(1)

        config = load_config(args.config)

        # Override config with command line arguments
        if args.data_dir:
            config["data_dir"] = args.data_dir
        if args.log_dir:
            config["log_dir"] = args.log_dir
        else:
            config["log_dir"] = config.get("log_dir", str(Path(config["data_dir"]) / "logs"))

        if args.years:
            config["years_to_check"] = args.years

        # Setup logging
        log_level = "ERROR" if args.quiet else args.log_level
        logger = setup_logging(config["log_dir"], log_level, config)

        logger.info(f"SEC EDGAR Feed Downloader v{__version__} starting")
        logger.info(f"Configuration loaded: {len(config)} settings")
        logger.debug(f"Full configuration: {json.dumps(config, indent=2)}")

        # Create and configure downloader
        downloader = None
        try:
            downloader = SECDownloader(config)
            downloader.set_logger(logger)

            # Handle health check
            if args.health_check or args.health_check_json:
                is_healthy, status = downloader.health_check(json_output=args.health_check_json)
                sys.exit(0 if is_healthy else 1)

            # Run download
            success = downloader.download_feed(
                dry_run=args.dry_run,
                force_recheck=args.force_recheck,
                years_back=args.years,
                year_range=args.year_range
            )

            if success:
                logger.info("SEC EDGAR Feed Downloader completed successfully")
                sys.exit(0)
            else:
                logger.error("SEC EDGAR Feed Downloader completed with errors")
                sys.exit(1)
        finally:
            # Cleanup resources on exit
            if downloader:
                downloader.cleanup()

    except ValidationError as e:
        print(f"Configuration Error: {e}")
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nInterrupted by user")
        sys.exit(130)
    except Exception as e:
        print(f"Fatal Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
