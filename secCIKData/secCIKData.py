#!/usr/bin/env python3
"""
Production-Ready SEC CIK Files Downloader

Downloads SEC company ticker files with comprehensive error handling,
retry logic, rate limiting, metadata tracking, and health monitoring.

Version: 1.0.0

Copyright © 2025 Ramanjit Parmar. All rights reserved.
PROPRIETARY AND CONFIDENTIAL - Authorized Use Only
"""

import json
import requests
import os
import sys
import hashlib
import shutil
import smtplib
import signal
import base64
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
from pathlib import Path
from logging.handlers import RotatingFileHandler
import logging
import argparse
import schedule
import time
from typing import Optional, Dict, Tuple, List
from urllib.parse import urlparse
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

# Import database tracking modules
sys.path.insert(0, str(Path(__file__).parent.parent))
from common.db_config import get_db_connection
from common.job_tracker import JobTracker

__version__ = "1.0.0"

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


def signal_handler(signum, frame):
    """Handle shutdown signals gracefully."""
    global shutdown_requested
    shutdown_requested = True
    print(f"\nReceived signal {signum}. Initiating graceful shutdown...")


class ValidationError(Exception):
    """Custom exception for validation errors."""
    pass


class DownloadError(Exception):
    """Custom exception for download errors."""
    pass


class ProductionSecDownloader:
    """Production-ready SEC CIK file downloader with comprehensive features."""

    def __init__(self, config: Dict):
        """
        Initialize the SEC file downloader with full configuration.

        Args:
            config: Complete configuration dictionary
        """
        self.config = config
        self.base_dir = Path(config["base_dir"])
        self.base_dir.mkdir(parents=True, exist_ok=True)

        # Create data directory structure (matching secEdgarData)
        # Allow explicit data_dir or default to base_dir/data
        if "data_dir" in config:
            self.data_dir = Path(config["data_dir"])
        else:
            self.data_dir = self.base_dir / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # Files subdirectory for downloads
        self.downloads_dir = self.data_dir / "files"
        self.downloads_dir.mkdir(exist_ok=True)

        # Metadata subdirectory
        self.metadata_dir = self.data_dir / "metadata"
        self.metadata_dir.mkdir(exist_ok=True)
        self.metadata_file = self.metadata_dir / "download_metadata.json"

        self.logs_dir = Path(config["log_dir"])
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        # Setup logging FIRST (before loading metadata)
        self.setup_logging()

        # Load metadata (logging is now available)
        self.metadata = self._load_metadata()

        # Validate configuration
        self._validate_config()

        # Setup HTTP session with retry logic
        self._setup_session()

        # Setup database connection and job tracker
        self.db_conn = get_db_connection(config, self.logger)
        self.job_tracker = JobTracker(self.db_conn, self.logger)

        # Statistics for monitoring
        self.stats = {
            "downloads_attempted": 0,
            "downloads_successful": 0,
            "downloads_failed": 0,
            "total_bytes_downloaded": 0,
            "start_time": None,
            "end_time": None
        }

    def setup_logging(self):
        """Setup production-ready logging with rotation."""
        log_file = self.logs_dir / "sec_cik_downloader.log"

        # Create logger
        self.logger = logging.getLogger(__name__)
        self.logger.setLevel(logging.INFO)

        # Remove existing handlers
        for handler in self.logger.handlers[:]:
            self.logger.removeHandler(handler)

        # File handler with rotation
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=self.config.get("log_max_bytes", 10485760),  # 10MB
            backupCount=self.config.get("log_backup_count", 5)
        )
        file_formatter = logging.Formatter(
            '%(asctime)s - %(funcName)s - %(levelname)s - %(message)s'
        )
        file_handler.setFormatter(file_formatter)
        file_handler.setLevel(logging.DEBUG)

        # Console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_formatter = logging.Formatter(
            '%(asctime)s - %(funcName)s - %(levelname)s - %(message)s'
        )
        console_handler.setFormatter(console_formatter)
        console_handler.setLevel(logging.INFO)

        # Add handlers
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)

        self.logger.info(f"Logging initialized. Log file: {log_file}")

    def _validate_config(self):
        """Validate configuration parameters."""
        # Validate allowed domains
        allowed_domains = self.config.get("allowed_domains", ["www.sec.gov", "data.sec.gov"])
        for file_key, url in self.config["file_urls"].items():
            parsed = urlparse(url)
            if parsed.scheme not in ["https"]:
                raise ValidationError(f"Only HTTPS URLs allowed. Invalid URL for {file_key}: {url}")
            if parsed.netloc not in allowed_domains:
                raise ValidationError(f"Domain not in allowed list for {file_key}: {parsed.netloc}")

        # Validate numeric ranges
        if not (0.01 <= self.config.get("request_delay", 0.1) <= 10.0):
            raise ValidationError("request_delay must be between 0.01 and 10.0 seconds")

        if not (1 <= self.config.get("timeout", 30) <= 300):
            raise ValidationError("timeout must be between 1 and 300 seconds")

        if not (1 <= self.config.get("max_retries", 3) <= 10):
            raise ValidationError("max_retries must be between 1 and 10")

        # Validate disk space settings
        if "min_disk_space_mb" in self.config:
            if not (100 <= self.config["min_disk_space_mb"] <= 100000):
                raise ValidationError("min_disk_space_mb must be between 100 and 100000")

        if "min_disk_space_percent" in self.config:
            if not (1 <= self.config["min_disk_space_percent"] <= 50):
                raise ValidationError("min_disk_space_percent must be between 1 and 50")

        self.logger.info("Configuration validation passed")

    def _setup_session(self):
        """Setup HTTP session with proper headers and retry configuration."""
        self.session = requests.Session()

        # Setup retry strategy
        retry_strategy = Retry(
            total=self.config.get("max_retries", 3),
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"]
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

        # Set headers
        self.session.headers.update({
            'User-Agent': self.config["user_agent"],
            'Accept-Encoding': 'gzip, deflate'
        })

        self.logger.debug("HTTP session configured with retry logic")

    def _load_metadata(self) -> Dict:
        """Load metadata from JSON file."""
        if not self.metadata_file.exists():
            return {}

        try:
            with open(self.metadata_file, 'r') as f:
                metadata = json.load(f)
                if not isinstance(metadata, dict):
                    raise ValidationError("Metadata file contains invalid format")
                return metadata
        except json.JSONDecodeError as e:
            self.logger.warning(f"Corrupted metadata file, starting fresh: {e}")
            # Backup corrupted file
            backup_path = self.metadata_file.with_suffix('.json.backup')
            try:
                self.metadata_file.rename(backup_path)
                self.logger.info(f"Backed up corrupted metadata to {backup_path}")
            except OSError:
                pass
            return {}
        except IOError as e:
            self.logger.error(f"Could not read metadata file: {e}")
            return {}

    def _save_metadata(self):
        """Save metadata to JSON file with atomic write."""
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

            self.logger.debug("Metadata saved successfully")

        except IOError as e:
            self.logger.error(f"Could not save metadata file: {e}")
            if temp_file.exists():
                temp_file.unlink()
            raise DownloadError(f"Failed to save metadata: {e}")

    def _get_file_hash(self, file_path: Path) -> Optional[str]:
        """Calculate SHA-256 hash of a file."""
        try:
            hash_sha256 = hashlib.sha256()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_sha256.update(chunk)
            return hash_sha256.hexdigest()
        except (IOError, OSError) as e:
            self.logger.error(f"Could not calculate hash for {file_path}: {e}")
            return None

    def _check_disk_space(self) -> Tuple[bool, str]:
        """Check if sufficient disk space is available."""
        try:
            usage = shutil.disk_usage(self.base_dir)
            free_bytes = usage.free
            free_mb = free_bytes / (1024 * 1024)
            free_percent = (free_bytes / usage.total) * 100

            # Check absolute minimum
            min_mb = self.config.get("min_disk_space_mb", 1000)  # Default 1GB
            if free_mb < min_mb:
                return False, f"Insufficient disk space: {free_mb:.2f}MB free, need {min_mb}MB"

            # Check percentage minimum
            min_percent = self.config.get("min_disk_space_percent", 10)  # Default 10%
            if free_percent < min_percent:
                return False, f"Insufficient disk space: {free_percent:.2f}% free, need {min_percent}%"

            self.logger.info(f"Disk space OK: {free_mb:.2f}MB ({free_percent:.2f}%) free")
            return True, f"Sufficient disk space: {free_mb:.2f}MB available"

        except Exception as e:
            self.logger.error(f"Could not check disk space: {e}")
            return True, "Disk space check failed, proceeding anyway"

    def download_file(self, url: str, file_key: str) -> Optional[Path]:
        """
        Download a file with comprehensive error handling and integrity checking.

        Args:
            url: URL to download from
            file_key: Key identifier for the file

        Returns:
            Path to downloaded file or None if failed
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.stats["downloads_attempted"] += 1

        # Determine file extension from URL path (ignoring query strings)
        parsed_url = urlparse(url)
        url_path = parsed_url.path
        file_extension = Path(url_path).suffix or '.txt'

        # Validate extension
        if file_extension not in ['.json', '.txt', '.csv', '.xlsx']:
            self.logger.warning(f"Unexpected file extension '{file_extension}', defaulting to .txt")
            file_extension = '.txt'

        filename = f"{file_key}_{timestamp}{file_extension}"
        file_path = self.downloads_dir / filename

        try:
            self.logger.info(f"Downloading {url}")

            # Make request
            response = self.session.get(url, timeout=self.config["timeout"], stream=True)
            response.raise_for_status()

            # Get content length
            content_length = int(response.headers.get('content-length', 0))

            # Check file size limit (default 100MB for CIK files)
            max_size_mb = self.config.get("max_file_size_mb", 100)
            max_size_bytes = max_size_mb * 1024 * 1024
            if content_length > max_size_bytes:
                raise DownloadError(
                    f"File too large: {content_length:,} bytes "
                    f"(max allowed: {max_size_bytes:,} bytes)"
                )

            # Download with progress tracking
            downloaded = 0
            with open(file_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)

            # Verify download (allow compression - downloaded bytes may be more than content-length for gzipped responses)
            # Only check if downloaded is significantly less than expected
            if content_length > 0 and downloaded < (content_length * 0.9):
                raise DownloadError(f"Incomplete download: {downloaded}/{content_length} bytes")

            # Handle file type specific processing
            if file_extension == '.json':
                # Validate JSON
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                # Rewrite formatted
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)

            # Set secure file permissions (rw-r-----)
            os.chmod(file_path, 0o640)

            # Calculate file hash
            file_hash = self._get_file_hash(file_path)
            file_size = file_path.stat().st_size

            # Update metadata
            self.metadata[file_key] = {
                'filename': filename,
                'local_path': str(file_path),
                'download_date': datetime.now().isoformat(),
                'url': url,
                'file_size': file_size,
                'file_hash': file_hash,
                'content_length': content_length,
                'downloader_version': __version__
            }

            self.stats["downloads_successful"] += 1
            self.stats["total_bytes_downloaded"] += file_size

            self.logger.info(f"Downloaded: {filename} ({file_size:,} bytes, hash: {file_hash[:8]}...)")
            return file_path

        except requests.RequestException as e:
            self.stats["downloads_failed"] += 1
            self.logger.error(f"Failed to download {url}: {e}")
            # Clean up partial file
            if file_path.exists():
                file_path.unlink()
            return None
        except json.JSONDecodeError as e:
            self.stats["downloads_failed"] += 1
            self.logger.error(f"Invalid JSON from {url}: {e}")
            if file_path.exists():
                file_path.unlink()
            return None
        except Exception as e:
            self.stats["downloads_failed"] += 1
            self.logger.error(f"Unexpected error downloading {url}: {e}", exc_info=True)
            if file_path.exists():
                file_path.unlink()
            return None

    def download_all_files(self) -> bool:
        """Download all SEC files with comprehensive monitoring."""
        global shutdown_requested

        self.stats["start_time"] = datetime.now()
        self.logger.info("="*80)
        self.logger.info(f"Starting SEC CIK files download - Version {__version__}")
        self.logger.info("="*80)

        # Start job tracking
        job_data = self.job_tracker.start_job(
            name="SEC CIK Data Download",
            triggered_by=self.config.get("triggered_by", "manual"),
            tags=["sec", "cik", "reference-data"],
            priority=5
        )
        job_id = job_data['id'] if job_data else None

        # Check disk space first
        space_ok, space_msg = self._check_disk_space()
        if not space_ok:
            self.logger.error(space_msg)
            self._send_alert("Disk Space Error", space_msg)
            if job_id:
                self.job_tracker.complete_job(job_id, 'failed', error_message=space_msg)
            return False

        success_count = 0
        total_count = len(self.config["file_urls"])

        for file_key, url in self.config["file_urls"].items():
            # Check for shutdown request
            if shutdown_requested:
                self.logger.warning("Shutdown requested, stopping downloads")
                if job_id:
                    self.job_tracker.complete_job(job_id, 'cancelled', error_message="Shutdown requested")
                return False

            try:
                result = self.download_file(url, file_key)
                if result:
                    success_count += 1

                # Update progress
                if job_id:
                    progress = (success_count / total_count) * 100.0
                    self.job_tracker.update_progress(job_id, progress, 'running')

                # Rate limiting
                time.sleep(self.config.get("request_delay", 0.1))

            except Exception as e:
                self.logger.error(f"Error processing {file_key}: {e}", exc_info=True)

        # Save metadata
        self._save_metadata()

        self.stats["end_time"] = datetime.now()
        duration = (self.stats["end_time"] - self.stats["start_time"]).total_seconds()

        # Log summary
        self.logger.info("="*80)
        self.logger.info("Download Summary:")
        self.logger.info(f"  Total files: {total_count}")
        self.logger.info(f"  Successful: {self.stats['downloads_successful']}")
        self.logger.info(f"  Failed: {self.stats['downloads_failed']}")
        self.logger.info(f"  Total bytes: {self.stats['total_bytes_downloaded']:,}")
        self.logger.info(f"  Duration: {duration:.2f} seconds")
        self.logger.info("="*80)

        # Send alert if failures
        error_message = None
        if self.stats["downloads_failed"] > 0:
            failure_rate = (self.stats["downloads_failed"] / total_count) * 100
            alert_threshold = self.config.get("alert_failure_threshold", 10)

            if failure_rate >= alert_threshold:
                subject = f"SEC CIK Download Failures: {self.stats['downloads_failed']}/{total_count}"
                message = f"""
Download completed with failures:

Total files: {total_count}
Successful: {self.stats['downloads_successful']}
Failed: {self.stats['downloads_failed']}
Failure rate: {failure_rate:.1f}%
Duration: {duration:.2f} seconds

Please check logs for details: {self.logs_dir}/sec_cik_downloader.log
"""
                self._send_alert(subject, message)
                error_message = f"{self.stats['downloads_failed']} of {total_count} files failed (failure rate: {failure_rate:.1f}%)"

        # Complete job tracking
        if job_id:
            if self.stats["downloads_failed"] == 0:
                self.job_tracker.complete_job(job_id, 'success')
            else:
                self.job_tracker.complete_job(job_id, 'failed', error_message=error_message)

        return self.stats["downloads_failed"] == 0

    def _send_alert(self, subject: str, message: str):
        """Send email alert on failures."""
        email_config = self.config.get("email_alerts")
        if not email_config or not email_config.get("enabled"):
            return

        try:
            msg = MIMEMultipart()
            msg['From'] = email_config["from_address"]
            msg['To'] = ", ".join(email_config["to_addresses"])
            msg['Subject'] = f"[SEC Downloader] {subject}"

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
                        self.logger.error(f"Failed to decrypt SMTP password: {e}")
                        return

                server.login(email_config["smtp_username"], smtp_password)

            server.send_message(msg)
            server.quit()

            self.logger.info(f"Alert email sent: {subject}")

        except Exception as e:
            self.logger.error(f"Failed to send email alert: {e}")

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
            "base_dir": self.base_dir.exists(),
            "downloads_dir": self.downloads_dir.exists(),
            "logs_dir": self.logs_dir.exists(),
            "metadata_dir": self.metadata_dir.exists()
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

    def list_downloads(self, limit: int = 10):
        """List recent downloads."""
        files = []
        for pattern in ["*.json", "*.txt"]:
            files.extend(self.downloads_dir.glob(pattern))

        files.sort(key=lambda x: x.stat().st_mtime, reverse=True)

        self.logger.info(f"Recent downloads (showing last {limit}):")
        for i, file_path in enumerate(files[:limit]):
            file_size = file_path.stat().st_size
            mod_time = datetime.fromtimestamp(file_path.stat().st_mtime)
            self.logger.info(f"  {i+1:2d}. {file_path.name} ({file_size:,} bytes) - {mod_time}")

    def cleanup_old_files(self, days_to_keep: int = 30):
        """Clean up files older than specified days."""
        cutoff_time = datetime.now() - timedelta(days=days_to_keep)
        cutoff_timestamp = cutoff_time.timestamp()

        deleted_count = 0
        deleted_bytes = 0

        for pattern in ["*.json", "*.txt"]:
            for file_path in self.downloads_dir.glob(pattern):
                if file_path.stat().st_mtime < cutoff_timestamp:
                    file_size = file_path.stat().st_size
                    file_path.unlink()
                    deleted_count += 1
                    deleted_bytes += file_size
                    self.logger.debug(f"Deleted old file: {file_path.name}")

        if deleted_count > 0:
            self.logger.info(f"Cleanup completed: {deleted_count} files deleted ({deleted_bytes:,} bytes freed)")
        else:
            self.logger.info("No old files to cleanup")

    def cleanup(self):
        """Cleanup resources on exit."""
        try:
            if hasattr(self, 'session'):
                self.session.close()
                self.logger.debug("HTTP session closed")
            if hasattr(self, 'job_tracker'):
                self.job_tracker.close()
        except Exception as e:
            if hasattr(self, 'logger'):
                self.logger.error(f"Error during cleanup: {e}")


def load_config(config_path: str) -> Dict:
    """Load and validate configuration from file."""
    config_file = Path(config_path)

    if not config_file.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    try:
        with open(config_file, 'r') as f:
            config = json.load(f)
            print(f"Loaded configuration from {config_path}")
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in config file {config_path}: {e}")
    except IOError as e:
        raise IOError(f"Could not read config file {config_path}: {e}")

    # Required fields
    required_fields = ["base_dir", "log_dir", "user_agent", "timeout", "file_urls"]
    missing_fields = [field for field in required_fields if field not in config]

    if missing_fields:
        raise ValueError(f"Missing required configuration fields: {', '.join(missing_fields)}")

    # Set defaults for optional fields
    config.setdefault("request_delay", 0.1)
    config.setdefault("max_retries", 3)
    config.setdefault("min_disk_space_mb", 1000)
    config.setdefault("min_disk_space_percent", 10)
    config.setdefault("log_max_bytes", 10485760)
    config.setdefault("log_backup_count", 5)
    config.setdefault("alert_failure_threshold", 10)
    config.setdefault("allowed_domains", ["www.sec.gov", "data.sec.gov"])
    config.setdefault("schedule_time", "09:00")
    config.setdefault("cleanup_days", 30)

    # Validate user agent contains email
    if "@" not in config["user_agent"]:
        print("Warning: user_agent should contain a valid email address for SEC compliance")

    # Validate file_urls is a dict
    if not isinstance(config.get("file_urls"), dict):
        raise ValueError("file_urls must be a dictionary mapping file keys to URLs")

    return config


def main():
    """Main function with command line interface."""
    # Setup signal handlers for graceful shutdown
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    parser = argparse.ArgumentParser(
        description="Production-Ready SEC CIK Files Downloader - Configuration file required"
    )
    parser.add_argument("--config", "-c", help="Path to configuration JSON file (required for most operations)")
    parser.add_argument("--run-once", action="store_true", help="Download once and exit")
    parser.add_argument("--schedule-time", help="Daily run time (HH:MM format, overrides config)")
    parser.add_argument("--cleanup-days", type=int, help="Days of files to keep (overrides config)")
    parser.add_argument("--list-files", action="store_true", help="List recent downloads and exit")
    parser.add_argument("--cleanup", action="store_true", help="Run cleanup and exit")
    parser.add_argument("--health-check", action="store_true", help="Run health check and exit")
    parser.add_argument("--health-check-json", action="store_true", help="Run health check with JSON output")
    parser.add_argument("--encrypt-password", action="store_true",
                        help="Encrypt a password for use in config file")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    args = parser.parse_args()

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

    # Load configuration (skip for --encrypt-password)
    if not args.encrypt_password:
        if not args.config:
            print("ERROR: --config is required for this operation")
            print("\nConfiguration file is required. Please provide a valid config file with --config")
            sys.exit(1)

        try:
            config = load_config(args.config)
        except (FileNotFoundError, ValueError, IOError) as e:
            print(f"ERROR: {e}")
            print("\nConfiguration file is required. Please provide a valid config file with --config")
            sys.exit(1)
    else:
        config = {}  # Not needed for password encryption

    # Override config with command line arguments
    if args.schedule_time:
        config["schedule_time"] = args.schedule_time
    if args.cleanup_days is not None:
        config["cleanup_days"] = args.cleanup_days

    # Initialize downloader
    downloader = None
    try:
        downloader = ProductionSecDownloader(config)
    except ValidationError as e:
        print(f"ERROR: Configuration validation failed: {e}")
        sys.exit(1)

    try:
        # Handle operations
        if args.health_check or args.health_check_json:
            is_healthy, status = downloader.health_check(json_output=args.health_check_json)
            sys.exit(0 if is_healthy else 1)

        if args.list_files:
            downloader.list_downloads()
            return

        if args.cleanup:
            downloader.cleanup_old_files(config["cleanup_days"])
            return

        if args.run_once:
            success = downloader.download_all_files()
            downloader.cleanup_old_files(config["cleanup_days"])
            sys.exit(0 if success else 1)
        else:
            # Schedule daily downloads
            schedule.every().day.at(config["schedule_time"]).do(downloader.download_all_files)
            schedule.every().day.at(config["schedule_time"]).do(downloader.cleanup_old_files, config["cleanup_days"])

            downloader.logger.info(f"Scheduled daily downloads at {config['schedule_time']}")
            downloader.logger.info("Press Ctrl+C to stop")

            try:
                while True:
                    schedule.run_pending()
                    time.sleep(60)
            except KeyboardInterrupt:
                downloader.logger.info("Shutting down...")
    finally:
        # Cleanup resources on exit
        if downloader:
            downloader.cleanup()


if __name__ == "__main__":
    main()
