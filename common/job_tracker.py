"""
Job Status Tracking Module

Provides JobTracker class for recording job execution metadata to PostgreSQL job_status table.
Complies with job_status schema rules: enum values, generated columns, constraints.

Copyright © 2025 Ramanjit Parmar. All rights reserved.
PROPRIETARY AND CONFIDENTIAL - Authorized Use Only
"""

import logging
import socket
from datetime import datetime
from typing import Optional, Dict, List, Any
import psycopg2
from psycopg2 import sql
import json


class JobTracker:
    """
    Track job execution lifecycle in PostgreSQL job_status table.

    Handles INSERT/UPDATE operations while enforcing schema rules:
    - Valid enum values for status
    - No inserts to generated column (duration_seconds)
    - Constraint validation (end_time >= start_time, etc.)
    """

    # Valid job_status enum values
    VALID_STATUSES = ['queued', 'running', 'failed', 'success', 'cancelled']

    def __init__(self, conn: Optional[psycopg2.extensions.connection], logger: Optional[logging.Logger] = None):
        """
        Initialize JobTracker.

        Args:
            conn: psycopg2 database connection (or None to disable tracking)
            logger: Optional logger for error messages
        """
        self.conn = conn
        self.logger = logger
        self.enabled = conn is not None

    def start_job(self,
                  name: str,
                  triggered_by: str = 'manual',
                  tags: Optional[List[str]] = None,
                  priority: int = 5) -> Optional[Dict[str, Any]]:
        """
        Insert a new job record with status='running'.

        Args:
            name: Job name (required)
            triggered_by: How the job was triggered ('scheduler', 'manual', 'api')
            tags: Optional list of tags for categorization
            priority: Job priority (default: 5)

        Returns:
            Dict with 'id' and 'correlation_id' if successful, None otherwise

        SQL generated:
            INSERT INTO job_status (name, start_time, status, triggered_by, host_machine, tags, priority, progress_percent)
            VALUES (%s, %s, 'running', %s, %s, %s::jsonb, %s, 0.00)
            RETURNING id, correlation_id;
        """
        if not self.enabled:
            return None

        try:
            cursor = self.conn.cursor()

            # Get host machine
            host_machine = socket.gethostname()

            # Prepare tags as JSONB
            tags_json = json.dumps(tags) if tags else None

            # INSERT statement
            query = """
                INSERT INTO job_status
                (name, start_time, status, triggered_by, host_machine, tags, priority, progress_percent)
                VALUES (%s, %s, 'running', %s, %s, %s::jsonb, %s, 0.00)
                RETURNING id, correlation_id;
            """

            cursor.execute(query, (
                name,
                datetime.now(),
                triggered_by,
                host_machine,
                tags_json,
                priority
            ))

            result = cursor.fetchone()
            self.conn.commit()

            job_data = {
                'id': result[0],
                'correlation_id': result[1]
            }

            if self.logger:
                self.logger.info(f"Started job tracking: {name} (id={job_data['id']}, correlation_id={job_data['correlation_id']})")

            cursor.close()
            return job_data

        except Exception as e:
            if self.logger:
                self.logger.error(f"Failed to start job tracking: {e}")
            if self.conn:
                self.conn.rollback()
            return None

    def update_progress(self,
                       job_id: Any,
                       progress_percent: float,
                       status: str = 'running') -> bool:
        """
        Update job progress and optionally status.

        Args:
            job_id: Job ID from start_job()
            progress_percent: Progress (0.00-100.00)
            status: Job status (default: 'running')

        Returns:
            True if successful, False otherwise

        Constraints enforced:
            - status must be in VALID_STATUSES
            - progress_percent must be 0.00-100.00
        """
        if not self.enabled:
            return False

        # Validate status
        if status not in self.VALID_STATUSES:
            if self.logger:
                self.logger.error(f"Invalid status: {status}. Must be one of {self.VALID_STATUSES}")
            return False

        # Validate progress
        if not (0.00 <= progress_percent <= 100.00):
            if self.logger:
                self.logger.error(f"Invalid progress_percent: {progress_percent}. Must be 0.00-100.00")
            return False

        try:
            cursor = self.conn.cursor()

            query = """
                UPDATE job_status
                SET progress_percent = %s,
                    status = %s
                WHERE id = %s;
            """

            cursor.execute(query, (progress_percent, status, job_id))
            self.conn.commit()

            if self.logger:
                self.logger.debug(f"Updated job {job_id}: progress={progress_percent}%, status={status}")

            cursor.close()
            return True

        except Exception as e:
            if self.logger:
                self.logger.error(f"Failed to update job progress: {e}")
            if self.conn:
                self.conn.rollback()
            return False

    def complete_job(self,
                    job_id: Any,
                    status: str,
                    error_message: Optional[str] = None,
                    error_details: Optional[str] = None,
                    next_scheduled_run: Optional[datetime] = None) -> bool:
        """
        Complete a job by setting end_time and final status.

        Args:
            job_id: Job ID from start_job()
            status: Final status ('success', 'failed', 'cancelled')
            error_message: Optional error message (for 'failed' status)
            error_details: Optional detailed error information
            next_scheduled_run: Optional next scheduled run time

        Returns:
            True if successful, False otherwise

        Constraints enforced:
            - status must be in VALID_STATUSES
            - end_time will be >= start_time (enforced by DB)
            - progress_percent set to 100.00 for 'success', unchanged for others
        """
        if not self.enabled:
            return False

        # Validate status
        if status not in self.VALID_STATUSES:
            if self.logger:
                self.logger.error(f"Invalid status: {status}. Must be one of {self.VALID_STATUSES}")
            return False

        try:
            cursor = self.conn.cursor()

            # Set progress to 100% if successful
            progress = 100.00 if status == 'success' else None

            if progress is not None:
                query = """
                    UPDATE job_status
                    SET status = %s,
                        end_time = %s,
                        progress_percent = %s,
                        error_message = %s,
                        error_details = %s,
                        next_scheduled_run = %s
                    WHERE id = %s;
                """
                cursor.execute(query, (
                    status,
                    datetime.now(),
                    progress,
                    error_message,
                    error_details,
                    next_scheduled_run,
                    job_id
                ))
            else:
                # Don't update progress if not success
                query = """
                    UPDATE job_status
                    SET status = %s,
                        end_time = %s,
                        error_message = %s,
                        error_details = %s,
                        next_scheduled_run = %s
                    WHERE id = %s;
                """
                cursor.execute(query, (
                    status,
                    datetime.now(),
                    error_message,
                    error_details,
                    next_scheduled_run,
                    job_id
                ))

            self.conn.commit()

            if self.logger:
                self.logger.info(f"Completed job {job_id}: status={status}")

            cursor.close()
            return True

        except Exception as e:
            if self.logger:
                self.logger.error(f"Failed to complete job: {e}")
            if self.conn:
                self.conn.rollback()
            return False

    def get_job_status(self, job_id: Any) -> Optional[Dict[str, Any]]:
        """
        Retrieve job status information.

        Args:
            job_id: Job ID

        Returns:
            Dictionary with job details or None if not found
        """
        if not self.enabled:
            return None

        try:
            cursor = self.conn.cursor()

            query = """
                SELECT id, name, start_time, end_time, status, triggered_by,
                       host_machine, error_message, retry_count, correlation_id,
                       progress_percent, priority, tags, duration_seconds
                FROM job_status
                WHERE id = %s;
            """

            cursor.execute(query, (job_id,))
            row = cursor.fetchone()

            if not row:
                cursor.close()
                return None

            job_data = {
                'id': row[0],
                'name': row[1],
                'start_time': row[2],
                'end_time': row[3],
                'status': row[4],
                'triggered_by': row[5],
                'host_machine': row[6],
                'error_message': row[7],
                'retry_count': row[8],
                'correlation_id': row[9],
                'progress_percent': float(row[10]) if row[10] else 0.0,
                'priority': row[11],
                'tags': row[12],
                'duration_seconds': float(row[13]) if row[13] else None
            }

            cursor.close()
            return job_data

        except Exception as e:
            if self.logger:
                self.logger.error(f"Failed to get job status: {e}")
            return None

    def increment_retry_count(self, job_id: Any) -> bool:
        """
        Increment retry_count for a job.

        Args:
            job_id: Job ID

        Returns:
            True if successful, False otherwise
        """
        if not self.enabled:
            return False

        try:
            cursor = self.conn.cursor()

            query = """
                UPDATE job_status
                SET retry_count = retry_count + 1
                WHERE id = %s;
            """

            cursor.execute(query, (job_id,))
            self.conn.commit()

            if self.logger:
                self.logger.debug(f"Incremented retry count for job {job_id}")

            cursor.close()
            return True

        except Exception as e:
            if self.logger:
                self.logger.error(f"Failed to increment retry count: {e}")
            if self.conn:
                self.conn.rollback()
            return False

    def close(self):
        """Close database connection."""
        if self.conn:
            try:
                self.conn.close()
                if self.logger:
                    self.logger.debug("Database connection closed")
            except Exception as e:
                if self.logger:
                    self.logger.error(f"Error closing database connection: {e}")
