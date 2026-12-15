import os
import sys
import time
import json
import logging
from datetime import datetime

from broker import broker

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("timetable_consumer")

TIMETABLE_PATH = os.getenv("TIMETABLE_PATH", "/workspace/scratch/lab7/timetable.json")

def wait_for_broker_with_backoff(max_wait_seconds: int = 30):
    """Waits for RabbitMQ / Event Broker readiness using exponential backoff."""
    attempt = 1
    backoff = 0.5
    start_time = time.time()
    
    while time.time() - start_time < max_wait_seconds:
        if broker.is_healthy():
            logger.info(json.dumps({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "timetable_consumer",
                "event": "broker_connection_established",
                "attempts": attempt
            }))
            return True
        logger.warning(json.dumps({
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "timetable_consumer",
            "event": "waiting_for_broker",
            "attempt": attempt,
            "next_retry_in_seconds": backoff
        }))
        time.sleep(backoff)
        attempt += 1
        backoff = min(backoff * 2, 5.0)
        
    raise ConnectionError(f"Timetable Consumer failed to connect to Event Broker after {max_wait_seconds}s")

def load_timetable() -> dict:
    if os.path.exists(TIMETABLE_PATH):
        try:
            with open(TIMETABLE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_timetable(data: dict):
    os.makedirs(os.path.dirname(TIMETABLE_PATH), exist_ok=True)
    temp_path = f"{TIMETABLE_PATH}.tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(temp_path, TIMETABLE_PATH)

def process_timetable_messages(single_run: bool = False, max_messages: int = 100):
    wait_for_broker_with_backoff()
    processed_count = 0

    while processed_count < max_messages:
        msg = broker.pop_message("timetable_queue")
        if not msg:
            if single_run:
                break
            time.sleep(0.1)
            continue

        msg_id = msg.get("message_id")
        exam_id = msg.get("exam_id")
        day = msg.get("day")

        if not exam_id or not day:
            broker.send_to_dlq("timetable_queue", msg, "Malformed message: Missing exam_id or day")
            continue

        if not broker.mark_processed("timetable", msg_id):
            log_line = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "timetable_consumer",
                "event": "duplicate_skipped",
                "message_id": msg_id,
                "exam_id": exam_id
            }
            logger.info(json.dumps(log_line))
            continue

        timetable = load_timetable()
        day_schedule = timetable.setdefault(day, [])

        if any(e["exam_id"] == exam_id for e in day_schedule):
            log_line = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "timetable_consumer",
                "event": "exam_already_in_timetable",
                "exam_id": exam_id,
                "day": day
            }
            logger.info(json.dumps(log_line))
            continue

        day_schedule.append({
            "exam_id": exam_id,
            "course_code": msg.get("course_code"),
            "start_hour": msg.get("start_hour"),
            "end_hour": msg.get("end_hour"),
            "room_id": msg.get("room_id"),
            "students_count": msg.get("students_count"),
            "added_at": datetime.utcnow().isoformat() + "Z"
        })

        save_timetable(timetable)
        processed_count += 1

        log_line = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "timetable_consumer",
            "event": "timetable_updated",
            "message_id": msg_id,
            "exam_id": exam_id,
            "day": day
        }
        logger.info(json.dumps(log_line))

if __name__ == "__main__":
    print("Starting Timetable Consumer Service...")
    process_timetable_messages(single_run=False)
