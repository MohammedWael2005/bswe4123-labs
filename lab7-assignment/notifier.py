import os
import sys
import time
import json
import random
import logging
from datetime import datetime

from broker import broker

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("notifier_worker")

WORKER_NAME = os.getenv("WORKER_NAME", "worker-1")
FAILURE_RATE = float(os.getenv("FAILURE_RATE", "0.0"))
OUTBOX_PATH = os.getenv("OUTBOX_PATH", "/workspace/scratch/lab7/outbox.txt")
MAX_ATTEMPTS = 3

def wait_for_broker_with_backoff(max_wait_seconds: int = 30):
    """Waits for RabbitMQ / Event Broker readiness using exponential backoff."""
    attempt = 1
    backoff = 0.5
    start_time = time.time()
    
    while time.time() - start_time < max_wait_seconds:
        if broker.is_healthy():
            logger.info(json.dumps({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": f"notifier_{WORKER_NAME}",
                "event": "broker_connection_established",
                "attempts": attempt
            }))
            return True
        logger.warning(json.dumps({
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": f"notifier_{WORKER_NAME}",
            "event": "waiting_for_broker",
            "attempt": attempt,
            "next_retry_in_seconds": backoff
        }))
        time.sleep(backoff)
        attempt += 1
        backoff = min(backoff * 2, 5.0)
        
    raise ConnectionError(f"Worker {WORKER_NAME} failed to connect to Event Broker after {max_wait_seconds}s")

def append_to_outbox(worker_name: str, msg: dict):
    os.makedirs(os.path.dirname(OUTBOX_PATH), exist_ok=True)
    entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "worker": worker_name,
        "message_id": msg.get("message_id"),
        "exam_id": msg.get("exam_id"),
        "course_code": msg.get("course_code"),
        "students_count": msg.get("students_count"),
        "action": f"Email sent to {msg.get('students_count', 0)} students for course {msg.get('course_code')}"
    }
    with open(OUTBOX_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

def process_notifier_messages(single_run: bool = False, max_messages: int = 100):
    wait_for_broker_with_backoff()
    processed_count = 0

    while processed_count < max_messages:
        msg = broker.pop_message("notifier_queue")
        if not msg:
            if single_run:
                break
            time.sleep(0.1)
            continue

        msg_id = msg.get("message_id")
        exam_id = msg.get("exam_id")
        attempts = msg.get("attempts", 0) + 1

        if not exam_id or not msg.get("course_code"):
            log_line = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": f"notifier_{WORKER_NAME}",
                "event": "malformed_message",
                "message_id": msg_id,
                "detail": "Missing exam_id or course_code"
            }
            logger.info(json.dumps(log_line))
            broker.send_to_dlq("notifier_queue", msg, "Malformed message: Missing required fields")
            continue

        if not broker.mark_processed("notifier", msg_id):
            log_line = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": f"notifier_{WORKER_NAME}",
                "event": "duplicate_skipped",
                "worker": WORKER_NAME,
                "message_id": msg_id,
                "exam_id": exam_id
            }
            logger.info(json.dumps(log_line))
            continue

        if FAILURE_RATE > 0 and random.random() < FAILURE_RATE:
            if attempts < MAX_ATTEMPTS:
                log_line = {
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": f"notifier_{WORKER_NAME}",
                    "event": "notification_failed_retry",
                    "worker": WORKER_NAME,
                    "message_id": msg_id,
                    "exam_id": exam_id,
                    "attempt": attempts,
                    "max_attempts": MAX_ATTEMPTS,
                    "reason": f"Simulated network failure (rate={FAILURE_RATE})"
                }
                logger.info(json.dumps(log_line))
                broker.nack_requeue("notifier_queue", msg)
                continue
            else:
                log_line = {
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": f"notifier_{WORKER_NAME}",
                    "event": "max_retries_exceeded_dlq",
                    "worker": WORKER_NAME,
                    "message_id": msg_id,
                    "exam_id": exam_id,
                    "attempts": attempts
                }
                logger.info(json.dumps(log_line))
                broker.send_to_dlq("notifier_queue", msg, f"Exceeded max retries ({MAX_ATTEMPTS}) due to simulated failure")
                continue

        append_to_outbox(WORKER_NAME, msg)
        processed_count += 1
        log_line = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": f"notifier_{WORKER_NAME}",
            "event": "notification_sent",
            "worker": WORKER_NAME,
            "message_id": msg_id,
            "exam_id": exam_id,
            "attempt": attempts
        }
        logger.info(json.dumps(log_line))

if __name__ == "__main__":
    print(f"Starting Notifier Worker ({WORKER_NAME})...")
    process_notifier_messages(single_run=False)
