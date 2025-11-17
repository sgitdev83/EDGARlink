# SEC Data Downloader System

Production-ready SEC data downloader system (v2.0.0) with comprehensive error handling, metadata management, file integrity verification, health monitoring, email alerting, and encrypted SMTP credentials.

---

## 📦 System Components

This system consists of two independent downloaders:

1. **[SEC CIK Data Downloader](#sec-cik-data-downloader)** - Downloads SEC company reference files (tickers, CIK mappings)
2. **[SEC EDGAR Feed Downloader](#sec-edgar-feed-downloader)** - Downloads SEC EDGAR filing feeds (daily tar.gz archives)

---

# SEC CIK Data Downloader

Downloads SEC company ticker files and CIK lookup reference data with production-ready features including encrypted passwords, health monitoring, and automatic scheduling.

## 📁 Directory Structure

```
secCIKData/
├── secCIKData.py              # Main downloader script
├── config_cik.json            # Production configuration (git-ignored)
├── config_cik.json.example    # Configuration template
├── config_cik_local.json      # Local development config (git-ignored)
├── data/                      # Created at runtime
│   ├── files/                # Downloaded files
│   └── metadata/             # Download metadata JSON
└── logs/                      # Log files (rotating)
    └── sec_cik_downloader.log
```

## 🚀 Quick Start

### Installation

```bash
# Install dependencies
pip install -r requirements.txt

# Create configuration from example
cp secCIKData/config_cik.json.example secCIKData/config_cik.json

# Edit configuration (see Configuration section below)
nano secCIKData/config_cik.json
```

### Basic Usage

```bash
# Health check
python secCIKData/secCIKData.py --config config_cik.json --health-check

# Download files once
python secCIKData/secCIKData.py --config config_cik.json --run-once

# Schedule daily downloads at 9 AM
python secCIKData/secCIKData.py --config config_cik.json --schedule-time "09:00"

# List recent downloads
python secCIKData/secCIKData.py --config config_cik.json --list-files

# Clean up files older than 60 days
python secCIKData/secCIKData.py --config config_cik.json --cleanup --cleanup-days 60
```

## ⚙️ Configuration

### Required Fields

| Field | Description | Example |
|-------|-------------|---------|
| `base_dir` | Base directory for the application | `/mnt/vpcStorage/data/secCIKData` |
| `data_dir` | Data storage directory (files + metadata) | `/mnt/vpcStorage/data/secCIKData/data` |
| `log_dir` | Log file directory | `/mnt/vpcStorage/data/secCIKData/logs` |
| `user_agent` | **Must contain valid email for SEC compliance** | `SEC File Downloader 2.0 (email@example.com)` |
| `timeout` | HTTP request timeout (seconds) | `30` |
| `file_urls` | Dictionary of file keys to SEC URLs | See example below |

### Optional Fields (with defaults)

| Field | Default | Description |
|-------|---------|-------------|
| `request_delay` | `0.1` | Delay between requests (seconds, SEC compliance) |
| `max_retries` | `3` | Maximum retry attempts for failed requests |
| `max_file_size_mb` | `100` | Maximum file download size (MB) |
| `min_disk_space_mb` | `1000` | Minimum free space required (MB) |
| `min_disk_space_percent` | `10` | Minimum free space required (%) |
| `log_max_bytes` | `10485760` | Max log file size before rotation (10MB) |
| `log_backup_count` | `5` | Number of backup log files to keep |
| `schedule_time` | `"09:00"` | Daily scheduled run time (HH:MM) |
| `cleanup_days` | `30` | Days to retain downloaded files |
| `allowed_domains` | `["www.sec.gov", "data.sec.gov"]` | Whitelist of allowed domains |
| `alert_failure_threshold` | `10` | Failure percentage before sending alert |

### Complete Configuration Example

```json
{
  "version": "2.0",
  "_comment": "Configuration file for SEC CIK Data Downloader",

  "base_dir": "/mnt/vpcStorage/data/secCIKData",
  "data_dir": "/mnt/vpcStorage/data/secCIKData/data",
  "log_dir": "/mnt/vpcStorage/data/secCIKData/logs",
  "user_agent": "SEC File Downloader 2.0 (your.email@example.com)",
  "timeout": 30,
  "request_delay": 0.1,
  "max_retries": 3,
  "max_file_size_mb": 100,
  "min_disk_space_mb": 1000,
  "min_disk_space_percent": 10,
  "log_max_bytes": 10485760,
  "log_backup_count": 5,
  "schedule_time": "09:00",
  "cleanup_days": 30,
  "allowed_domains": [
    "www.sec.gov",
    "data.sec.gov",
    "www.iso20022.org"
  ],
  "alert_failure_threshold": 10,
  "email_alerts": {
    "enabled": true,
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_username": "your-email@gmail.com",
    "smtp_password": "encrypted-password-here",
    "smtp_password_encrypted": true,
    "from_address": "your-email@gmail.com",
    "to_addresses": ["alert@example.com"]
  },
  "file_urls": {
    "company_tickers": "https://www.sec.gov/files/company_tickers.json",
    "company_tickers_exchange": "https://www.sec.gov/files/company_tickers_exchange.json",
    "company_tickers_mf": "https://www.sec.gov/data/company_tickers_mf.json",
    "cik_lookup_data": "https://www.sec.gov/Archives/edgar/cik-lookup-data.txt",
    "market_identifier_codes": "https://www.iso20022.org/sites/default/files/ISO10383_MIC/ISO10383_MIC.csv"
  }
}
```

## 🔐 SMTP Password Encryption

### Step 1: Encrypt Your Password

```bash
python secCIKData/secCIKData.py --encrypt-password
```

**Interactive prompts:**
```
Password Encryption Utility
========================================
Enter password to encrypt: ********
Confirm password: ********
Enter encryption passphrase: ****************
Confirm passphrase: ****************

========================================
Encrypted password:
gAAAAABhY2RlZmdoaWprbG1ub3BxcnN0dXZ3eHl6MDEyMzQ1Njc4OQ==

Add to your config file:
  "smtp_password": "gAAAAABhY2RlZmdoaWprbG1ub3BxcnN0dXZ3eHl6MDEyMzQ1Njc4OQ==",
  "smtp_password_encrypted": true

Set environment variable before running:
  export SMTP_ENCRYPTION_KEY='your-passphrase'
========================================
```

### Step 2: Update Configuration

```json
{
  "email_alerts": {
    "enabled": true,
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_username": "your-email@gmail.com",
    "smtp_password": "gAAAAABhY2RlZmdoaWprbG1ub3BxcnN0dXZ3eHl6MDEyMzQ1Njc4OQ==",
    "smtp_password_encrypted": true,
    "from_address": "your-email@gmail.com",
    "to_addresses": ["alert@example.com"]
  }
}
```

### Step 3: Set Environment Variable

**Current session:**
```bash
export SMTP_ENCRYPTION_KEY='your-passphrase'
```

**Permanent (add to shell profile):**
```bash
echo 'export SMTP_ENCRYPTION_KEY="your-passphrase"' >> ~/.bashrc
source ~/.bashrc
```

**For systemd service:**
```ini
[Service]
Environment="SMTP_ENCRYPTION_KEY=your-passphrase"
```

**For cron:**
```bash
0 9 * * * SMTP_ENCRYPTION_KEY='passphrase' python /path/to/secCIKData.py --config /path/to/config.json --run-once
```

## 📊 Use Cases

### Use Case 1: Daily Scheduled Downloads

**Scenario:** Automatically download CIK reference files every morning at 9 AM.

```bash
# Run in background with scheduling
nohup python secCIKData/secCIKData.py --config config_cik.json --schedule-time "09:00" &
```

**Benefits:**
- Always have the latest company ticker mappings
- Automatic cleanup of old files
- Email alerts if downloads fail

### Use Case 2: One-Time Data Pull

**Scenario:** Quick download of current reference files for analysis.

```bash
python secCIKData/secCIKData.py --config config_cik.json --run-once
```

**Files downloaded:**
- `company_tickers_20251116_090000.json` - Ticker to CIK mappings
- `cik_lookup_data_20251116_090000.txt` - Full CIK reference
- `market_identifier_codes_20251116_090000.csv` - Exchange codes

### Use Case 3: Production Deployment with Monitoring

**Scenario:** Deploy to production server with health monitoring and alerts.

**Setup systemd service:**

Create `/etc/systemd/system/sec-cik-downloader.service`:
```ini
[Unit]
Description=SEC CIK Data Downloader
After=network.target

[Service]
Type=oneshot
User=secdata
WorkingDirectory=/opt/sec-downloader
Environment="SMTP_ENCRYPTION_KEY=your-secure-passphrase"
ExecStart=/usr/bin/python3 /opt/sec-downloader/secCIKData/secCIKData.py \
  --config /etc/sec-downloader/config_cik.json \
  --run-once
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

Create `/etc/systemd/system/sec-cik-downloader.timer`:
```ini
[Unit]
Description=SEC CIK Data Downloader Timer

[Timer]
OnCalendar=daily
OnCalendar=09:00
Persistent=true

[Install]
WantedBy=timers.target
```

**Enable and start:**
```bash
sudo systemctl daemon-reload
sudo systemctl enable sec-cik-downloader.timer
sudo systemctl start sec-cik-downloader.timer
sudo systemctl status sec-cik-downloader.timer
```

**Monitor:**
```bash
# Check service status
sudo systemctl status sec-cik-downloader

# View logs
sudo journalctl -u sec-cik-downloader -f

# Health check
python secCIKData/secCIKData.py --config /etc/sec-downloader/config_cik.json --health-check-json
```

### Use Case 4: Development/Testing with Local Config

**Scenario:** Test downloads locally before deploying to production.

```bash
# Use local config
python secCIKData/secCIKData.py --config config_cik_local.json --run-once

# Dry run (if implemented)
python secCIKData/secCIKData.py --config config_cik_local.json --list-files
```

## 📋 Command Reference

```bash
# Version check
python secCIKData.py --version

# Encrypt SMTP password (interactive)
python secCIKData.py --encrypt-password

# Health checks
python secCIKData.py --config config.json --health-check
python secCIKData.py --config config.json --health-check-json

# Download operations
python secCIKData.py --config config.json --run-once
python secCIKData.py --config config.json --schedule-time "09:00"

# Maintenance
python secCIKData.py --config config.json --list-files
python secCIKData.py --config config.json --cleanup --cleanup-days 60
```

## 🎯 Downloaded Files

| File Key | URL | Description | Typical Size |
|----------|-----|-------------|--------------|
| `company_tickers` | https://www.sec.gov/files/company_tickers.json | Ticker to CIK mappings | ~500 KB |
| `company_tickers_exchange` | https://www.sec.gov/files/company_tickers_exchange.json | Exchange-specific ticker data | ~2 MB |
| `company_tickers_mf` | https://www.sec.gov/data/company_tickers_mf.json | Mutual fund ticker data | ~100 KB |
| `cik_lookup_data` | https://www.sec.gov/Archives/edgar/cik-lookup-data.txt | CIK lookup reference | ~15 MB |
| `market_identifier_codes` | https://www.iso20022.org/sites/default/files/ISO10383_MIC/ISO10383_MIC.csv | Market identifier codes | ~500 KB |

**File naming:** `{file_key}_{YYYYMMDD_HHMMSS}.{ext}`

---

# SEC EDGAR Feed Downloader

Downloads SEC EDGAR filing feed files with hierarchical directory traversal, smart re-download logic, and file versioning.

## 📁 Directory Structure

```
secEdgarData/
├── secEdgarData.py              # Main downloader script
├── secEdgarDataWrapper.sh       # Production wrapper script
├── config_edgar.json            # Production configuration (git-ignored)
├── config_edgar.json.example    # Configuration template
├── config_edgar_local.json      # Local development config (git-ignored)
├── data/                        # Created at runtime
│   ├── files/                  # Downloaded files (YEAR/QTR structure)
│   │   ├── 2024/
│   │   │   ├── QTR1/
│   │   │   │   ├── 20240102.nc.tar.gz
│   │   │   │   └── 20240103.nc.tar.gz
│   │   │   └── QTR2/
│   │   └── 2025/
│   └── metadata/               # Download metadata JSON
└── logs/                        # Log files (rotating)
    └── sec_edgar_downloader.log
```

## 🚀 Quick Start

### Installation

```bash
# Install dependencies
pip install -r requirements.txt

# Create configuration from example
cp secEdgarData/config_edgar.json.example secEdgarData/config_edgar.json

# Edit configuration
nano secEdgarData/config_edgar.json
```

### Basic Usage

```bash
# Health check
python secEdgarData/secEdgarData.py --config config_edgar.json --health-check

# Download last 2 years
python secEdgarData/secEdgarData.py --config config_edgar.json

# Download specific year range
python secEdgarData/secEdgarData.py --config config_edgar.json --year-range "2023-2024"

# Dry run (see what would be downloaded)
python secEdgarData/secEdgarData.py --config config_edgar.json --dry-run --years 1

# Force recheck all files
python secEdgarData/secEdgarData.py --config config_edgar.json --force-recheck
```

## ⚙️ Configuration

### Required Fields

| Field | Description | Example |
|-------|-------------|---------|
| `base_dir` | SEC EDGAR feed base URL | `https://www.sec.gov/Archives/edgar/Feed` |
| `data_dir` | Data storage directory (files + metadata) | `/mnt/vpcStorage/data/secEdgarData/data` |
| `log_dir` | Log file directory | `/mnt/vpcStorage/data/secEdgarData/logs` |
| `user_agent` | **Must contain valid email for SEC compliance** | `SEC EDGAR Downloader 2.0 (email@example.com)` |
| `timeout` | HTTP request timeout (seconds) | `60` |

### Optional Fields (with defaults)

| Field | Default | Description |
|-------|---------|-------------|
| `request_delay` | `0.1` | Delay between requests (seconds, SEC compliance) |
| `chunk_size` | `8192` | Download chunk size (bytes) |
| `max_retries` | `3` | Maximum retry attempts |
| `retry_delay` | `5` | Delay between retry attempts (seconds) |
| `years_to_check` | `2` | Default number of years to process |
| `max_file_size_mb` | `2000` | Maximum file download size (2GB for EDGAR feeds) |
| `min_disk_space_mb` | `5000` | Minimum free space required (5GB) |
| `min_disk_space_percent` | `10` | Minimum free space required (%) |
| `log_max_bytes` | `10485760` | Max log file size before rotation (10MB) |
| `log_backup_count` | `5` | Number of backup log files |
| `file_extensions` | `[".tar.gz", ".nc.tar.gz", ".gz", ".zip"]` | File types to download |
| `allowed_domains` | `["www.sec.gov", "data.sec.gov"]` | Whitelist of allowed domains |
| `alert_failure_threshold` | `10` | Failure percentage before sending alert |

### Complete Configuration Example

```json
{
  "version": "2.0",
  "_comment": "Configuration file for SEC EDGAR Feed Downloader",

  "base_dir": "https://www.sec.gov/Archives/edgar/Feed",
  "data_dir": "/mnt/vpcStorage/data/secEdgarData/data",
  "log_dir": "/mnt/vpcStorage/data/secEdgarData/logs",
  "user_agent": "SEC EDGAR Downloader 2.0 (your.email@example.com)",
  "timeout": 60,
  "request_delay": 0.1,
  "chunk_size": 8192,
  "max_retries": 3,
  "retry_delay": 5,
  "years_to_check": 2,
  "file_extensions": [".tar.gz", ".nc.tar.gz", ".gz", ".zip"],
  "log_max_bytes": 10485760,
  "log_backup_count": 5,
  "max_file_size_mb": 2000,
  "min_disk_space_mb": 5000,
  "min_disk_space_percent": 10,
  "allowed_domains": ["www.sec.gov", "data.sec.gov"],
  "alert_failure_threshold": 10,
  "email_alerts": {
    "enabled": true,
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_username": "your-email@gmail.com",
    "smtp_password": "encrypted-password-here",
    "smtp_password_encrypted": true,
    "from_address": "your-email@gmail.com",
    "to_addresses": ["alert@example.com"]
  }
}
```

## 🔐 SMTP Password Encryption

**Same process as CIK downloader:**

```bash
# Encrypt password
python secEdgarData/secEdgarData.py --encrypt-password

# Set environment variable
export SMTP_ENCRYPTION_KEY='your-passphrase'

# Run downloader
python secEdgarData/secEdgarData.py --config config_edgar.json
```

See [CIK Data Downloader - SMTP Password Encryption](#smtp-password-encryption) for detailed steps.

## 📊 Use Cases

### Use Case 1: Historical Data Download

**Scenario:** Download 5 years of EDGAR filings for research.

```bash
python secEdgarData/secEdgarData.py --config config_edgar.json --years 5
```

**Expected behavior:**
- Downloads files from 2020-2025
- Processes all quarters (QTR1-QTR4) for each year
- Skips already downloaded files (based on metadata)
- Total download size: ~500GB - 1TB

### Use Case 2: Specific Year Range

**Scenario:** Download filings for a specific time period (e.g., 2022-2023).

```bash
python secEdgarData/secEdgarData.py --config config_edgar.json --year-range "2022-2023"
```

**Benefits:**
- Precise control over date ranges
- Useful for focused research periods
- Avoids unnecessary downloads

### Use Case 3: Daily Updates with Smart Re-download

**Scenario:** Run daily to capture new filings, only downloading changed files.

**Initial run:**
```bash
python secEdgarData/secEdgarData.py --config config_edgar.json --years 1
```

**Daily updates (cron):**
```cron
# Run at midnight daily
0 0 * * * SMTP_ENCRYPTION_KEY='passphrase' /path/to/secEdgarDataWrapper.sh --config /path/to/config_edgar.json
```

**Smart re-download logic:**
- Checks Last-Modified header
- Compares ETag values
- Only downloads if file changed on server
- Creates versioned files (e.g., `20240102.nc.tar.gz`, `20240102_v2.nc.tar.gz`)

### Use Case 4: Dry Run Before Production

**Scenario:** Test configuration without actually downloading files.

```bash
python secEdgarData/secEdgarData.py --config config_edgar.json --dry-run --year-range "2024"
```

**Output:**
```
DRY RUN MODE - No files will be downloaded
Processing year: 2024
Found 250 downloadable files in 2024/QTR1
DRY RUN: Would download https://www.sec.gov/Archives/edgar/Feed/2024/QTR1/20240102.nc.tar.gz
...
```

### Use Case 5: Production Deployment with Wrapper Script

**Scenario:** Use the production wrapper script for enhanced logging and error handling.

```bash
# Using wrapper script (recommended)
./secEdgarDataWrapper.sh --config config_edgar.json

# With custom log directory
SEC_EDGAR_LOG_DIR=/var/log/sec ./secEdgarDataWrapper.sh --config config_edgar.json
```

**Wrapper script features:**
- Virtual environment management
- Enhanced error handling
- Timestamped log files
- Exit code handling (0/1/2/3/4)
- Color-coded console output

### Use Case 6: Force Recheck All Files

**Scenario:** Re-verify all files against server (e.g., after metadata corruption).

```bash
python secEdgarData/secEdgarData.py --config config_edgar.json --force-recheck --years 1
```

**Use when:**
- Metadata file was corrupted or lost
- Suspecting missed updates
- After server-side file changes

## 📋 Command Reference

```bash
# Version check
python secEdgarData.py --version

# Encrypt SMTP password (interactive)
python secEdgarData.py --encrypt-password

# Health checks
python secEdgarData.py --config config.json --health-check
python secEdgarData.py --config config.json --health-check-json

# Download operations
python secEdgarData.py --config config.json                          # Last 2 years (default)
python secEdgarData.py --config config.json --years 5                # Last 5 years
python secEdgarData.py --config config.json --year-range "2020-2023" # Specific range
python secEdgarData.py --config config.json --year-range "2024"      # Single year

# Dry run
python secEdgarData.py --config config.json --dry-run --years 1

# Force operations
python secEdgarData.py --config config.json --force-recheck

# Wrapper script
./secEdgarDataWrapper.sh --config config.json

# Debug mode
python secEdgarData.py --config config.json --log-level DEBUG
```

## 📦 Downloaded Files Structure

```
data/files/
├── 2024/
│   ├── QTR1/
│   │   ├── 20240102.nc.tar.gz           # Non-corrected filing
│   │   ├── 20240103.nc.tar.gz
│   │   └── 20240105_v2.nc.tar.gz        # Versioned (file changed on server)
│   ├── QTR2/
│   ├── QTR3/
│   └── QTR4/
└── 2025/
    └── QTR1/
```

**File naming:**
- Standard: `YYYYMMDD.nc.tar.gz` (non-corrected filing)
- Standard: `YYYYMMDD.tar.gz` (corrected filing)
- Versioned: `YYYYMMDD_v2.nc.tar.gz` (when file changes on server)

---

# Common Features (Both Downloaders)

## 🔒 Security Features

### Password Encryption
- **Algorithm**: Fernet (AES-128 in CBC mode with HMAC)
- **Key Derivation**: PBKDF2 with SHA-256
- **Iterations**: 100,000 (OWASP recommended)
- **Salt**: Random 16-byte salt per encryption

### Best Practices
✅ **DO:**
- Use strong passphrases (16+ characters, mixed case, numbers, symbols)
- Store passphrases in environment variables or secret managers
- Use different passphrases for dev/staging/production
- Rotate passphrases periodically

❌ **DON'T:**
- Commit passphrases to version control
- Store passphrases in config files
- Share passphrases via email/chat
- Use weak passphrases

### File Security
- Downloaded files set to `0o640` (rw-r-----)
- Metadata files protected with atomic writes
- Backup files created during updates

## 📊 Monitoring & Health Checks

### Health Check JSON Output

```json
{
  "timestamp": "2025-11-16T10:30:00.123456",
  "version": "2.0.0",
  "status": "healthy",
  "checks": {
    "directories": {
      "data_dir": true,
      "download_dir": true,
      "metadata_dir": true
    },
    "disk_space": {
      "ok": true,
      "message": "Sufficient disk space: 2500.00MB available"
    },
    "metadata": {
      "exists": true,
      "entries": 42
    },
    "sec_connectivity": {
      "ok": true,
      "status_code": 200
    }
  }
}
```

### Prometheus Integration Example

```python
import json
import subprocess

result = subprocess.run(
    ["python", "secCIKData/secCIKData.py", "--config", "config.json", "--health-check-json"],
    capture_output=True,
    text=True
)
health = json.loads(result.stdout)

# Export metrics
sec_downloader_health.labels(component="cik").set(1 if health["status"] == "healthy" else 0)
sec_downloader_metadata_entries.labels(component="cik").set(health["checks"]["metadata"]["entries"])
```

## 📧 Email Alerting

### Gmail Setup

1. Enable 2FA on your Google account
2. Generate App Password: https://myaccount.google.com/apppasswords
3. Encrypt the app password:
   ```bash
   python secCIKData/secCIKData.py --encrypt-password
   ```
4. Add to config:
   ```json
   {
     "email_alerts": {
       "enabled": true,
       "smtp_host": "smtp.gmail.com",
       "smtp_port": 587,
       "smtp_username": "your-email@gmail.com",
       "smtp_password": "encrypted-password-here",
       "smtp_password_encrypted": true,
       "from_address": "your-email@gmail.com",
       "to_addresses": ["alert@example.com"]
     }
   }
   ```

### Alert Triggers

Alerts are sent when:
- Failure rate exceeds `alert_failure_threshold` (default: 10%)
- Disk space check fails
- Critical errors occur

### Sample Alert Email

```
Subject: [SEC Downloader] SEC CIK Download Failures: 2/20

Download completed with failures:

Total files: 20
Successful: 18
Failed: 2
Failure rate: 10.0%
Duration: 12.34 seconds

Please check logs for details: /var/log/sec/sec_cik_downloader.log
```

## 🐛 Troubleshooting

### Common Issues

**"Configuration file not found"**
- Ensure config file exists at specified path
- Use absolute or relative path
- Check file permissions

**"Insufficient disk space"**
- Check `min_disk_space_mb` and `min_disk_space_percent`
- Free up disk space or adjust thresholds
- Review `cleanup_days` setting

**"File too large"**
- Increase `max_file_size_mb` in config
- CIK files: typically < 100MB
- EDGAR files: can be 500MB - 2GB

**"Only HTTPS URLs allowed"**
- All URLs must use HTTPS protocol
- Check `file_urls` in config

**"Domain not in allowed list"**
- Add domain to `allowed_domains` array
- Default: `www.sec.gov`, `data.sec.gov`

**"SMTP password is encrypted but SMTP_ENCRYPTION_KEY environment variable not set"**
- Set the environment variable: `export SMTP_ENCRYPTION_KEY='passphrase'`
- Verify it's set in your shell/service configuration

**"Failed to decrypt password"**
- Verify passphrase matches what was used during encryption
- Check encrypted password wasn't modified in config
- Re-encrypt if needed

## 📚 Dependencies

```
# Core dependencies
requests==2.32.3          # HTTP operations
urllib3==2.2.1            # HTTP retry logic
pandas==2.2.3             # Data handling
numpy==2.1.2              # Numerical operations

# Security
cryptography==42.0.5      # Password encryption

# Scheduling
schedule==1.2.0           # Task scheduling (CIK downloader)

# File handling
tqdm==4.66.5              # Progress bars
deepdiff==8.0.1           # JSON comparison
python-dotenv==1.0.1      # Environment variables
loguru==0.7.2             # Advanced logging
python-dateutil==2.9.0.post0
```

## 📄 License

**Proprietary and Confidential**

Copyright © 2025 Ramanjit Parmar. All rights reserved.

This software and associated documentation files (the "Software") are the proprietary and confidential information of Ramanjit Parmar. The Software is provided for authorized use only and may not be:

- Used, copied, modified, or distributed without authorization
- Reverse engineered, decompiled, or disassembled
- Sublicensed, sold, or transferred to any third party
- Used for any purpose other than as authorized

Unauthorized use, disclosure, or distribution of this Software is strictly prohibited and may result in severe civil and criminal penalties.

Governed by the laws of the State of New York and the United States of America.

## 🤝 Contributing

**Private Project**

This is a private, proprietary project.

For authorized contributors:
- Contact ramanjit.parmar@smartglobalit.com for access and contribution guidelines
- All contributions must follow established coding standards
- Code reviews are required for all changes
- Maintain confidentiality of all project materials

## 📞 Support

For detailed implementation information and development guidelines, see:
- [CLAUDE.md](CLAUDE.md) - Complete technical documentation
- [requirements.txt](requirements.txt) - Python dependencies
- Configuration examples in each component directory

---

**Version**: 2.0.0
**Last Updated**: 2025-11-16
