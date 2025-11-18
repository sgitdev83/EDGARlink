"""
Database Configuration and Connection Management

Provides utilities for connecting to PostgreSQL database with support for:
- Encrypted password handling
- Connection pooling
- Environment variable overrides
- Graceful error handling

Copyright © 2025 Ramanjit Parmar. All rights reserved.
PROPRIETARY AND CONFIDENTIAL - Authorized Use Only
"""

import os
import logging
from typing import Optional, Dict
import psycopg2
from psycopg2 import pool
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    """Derive encryption key from passphrase using PBKDF2."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode()))


def decrypt_db_password(encrypted_password: str, passphrase: str) -> str:
    """
    Decrypt database password using Fernet symmetric encryption.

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
        raise ValueError(f"Failed to decrypt database password: {e}")


def get_db_connection(config: Dict, logger: Optional[logging.Logger] = None) -> Optional[psycopg2.extensions.connection]:
    """
    Create a PostgreSQL database connection from configuration.

    Args:
        config: Configuration dictionary containing database settings
        logger: Optional logger for error messages

    Returns:
        psycopg2 connection object or None if connection fails or is disabled

    Configuration format:
        {
            "database": {
                "enabled": true,
                "host": "localhost",
                "port": 5432,
                "database": "sec_data",
                "username": "sec_user",
                "password": "encrypted-or-plain-password",
                "password_encrypted": false,
                "connection_timeout": 10
            }
        }
    """
    db_config = config.get("database", {})

    # Check if database tracking is enabled
    if not db_config.get("enabled", False):
        if logger:
            logger.debug("Database tracking is disabled")
        return None

    try:
        # Get database credentials
        host = db_config.get("host", os.getenv("DB_HOST", "localhost"))
        port = db_config.get("port", int(os.getenv("DB_PORT", "5432")))
        database = db_config.get("database", os.getenv("DB_NAME", "sec_data"))
        username = db_config.get("username", os.getenv("DB_USER", "sec_user"))
        password = db_config.get("password", "")

        # Decrypt password if encrypted
        if db_config.get("password_encrypted", False):
            passphrase = os.getenv('DB_ENCRYPTION_KEY')
            if not passphrase:
                raise ValueError(
                    "Database password is encrypted but DB_ENCRYPTION_KEY "
                    "environment variable not set"
                )
            password = decrypt_db_password(password, passphrase)
        else:
            # Check for password in environment variable
            password = os.getenv("DB_PASSWORD", password)

        # Connection parameters
        connection_timeout = db_config.get("connection_timeout", 10)

        # Create connection
        conn = psycopg2.connect(
            host=host,
            port=port,
            database=database,
            user=username,
            password=password,
            connect_timeout=connection_timeout,
            application_name="SEC Data Downloader"
        )

        if logger:
            logger.debug(f"Successfully connected to database: {database}@{host}:{port}")

        return conn

    except Exception as e:
        if logger:
            logger.warning(f"Failed to connect to database: {e}")
        else:
            print(f"WARNING: Database connection failed: {e}")
        return None


def create_connection_pool(config: Dict, min_conn: int = 1, max_conn: int = 5,
                          logger: Optional[logging.Logger] = None) -> Optional[pool.SimpleConnectionPool]:
    """
    Create a connection pool for database operations.

    Args:
        config: Configuration dictionary containing database settings
        min_conn: Minimum number of connections in pool
        max_conn: Maximum number of connections in pool
        logger: Optional logger for error messages

    Returns:
        SimpleConnectionPool object or None if creation fails
    """
    db_config = config.get("database", {})

    if not db_config.get("enabled", False):
        return None

    try:
        host = db_config.get("host", os.getenv("DB_HOST", "localhost"))
        port = db_config.get("port", int(os.getenv("DB_PORT", "5432")))
        database = db_config.get("database", os.getenv("DB_NAME", "sec_data"))
        username = db_config.get("username", os.getenv("DB_USER", "sec_user"))
        password = db_config.get("password", "")

        # Decrypt password if encrypted
        if db_config.get("password_encrypted", False):
            passphrase = os.getenv('DB_ENCRYPTION_KEY')
            if not passphrase:
                raise ValueError(
                    "Database password is encrypted but DB_ENCRYPTION_KEY "
                    "environment variable not set"
                )
            password = decrypt_db_password(password, passphrase)
        else:
            password = os.getenv("DB_PASSWORD", password)

        # Create connection pool
        connection_pool = pool.SimpleConnectionPool(
            min_conn,
            max_conn,
            host=host,
            port=port,
            database=database,
            user=username,
            password=password,
            application_name="SEC Data Downloader"
        )

        if logger:
            logger.debug(f"Created connection pool ({min_conn}-{max_conn} connections)")

        return connection_pool

    except Exception as e:
        if logger:
            logger.warning(f"Failed to create connection pool: {e}")
        return None


def test_connection(config: Dict, logger: Optional[logging.Logger] = None) -> bool:
    """
    Test database connection and return success status.

    Args:
        config: Configuration dictionary
        logger: Optional logger

    Returns:
        True if connection successful, False otherwise
    """
    conn = get_db_connection(config, logger)
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.close()
            conn.close()
            return True
        except Exception as e:
            if logger:
                logger.error(f"Database connection test failed: {e}")
            if conn:
                conn.close()
            return False
    return False
