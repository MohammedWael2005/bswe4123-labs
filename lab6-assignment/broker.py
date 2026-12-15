import os
import json
import time
import uuid
import logging
from typing import Dict, List, Optional, Any

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("event_broker")

STORAGE_PATH = os.getenv("BROKER_STORAGE_PATH", "/workspace/scratch/lab6/broker_storage.json")

class EventBroker:
    """
    Persistent Topic Exchange & Durable Queue Broker for Exam Events.
    Implements RabbitMQ-like Topic Exchange, Durable Queues, DLQ, and Ack semantics.
    """
    def __init__(self, storage_path: str = STORAGE_PATH):
        self.storage_path = storage_path
        self._ensure_storage()

    def _ensure_storage(self):
        os.makedirs(os.path.dirname(self.storage_path), exist_ok=True)
        if not os.path.exists(self.storage_path):
            initial_data = {
                "exchanges": {"exam_events": "topic"},
                "queues": {
                    "notifier_queue": [],
                    "timetable_queue": [],
                    "dead_letter_queue": []
                },
                "processed_messages": []
            }
            self._save(initial_data)

    def _load(self) -> Dict[str, Any]:
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"queues": {"notifier_queue": [], "timetable_queue": [], "dead_letter_queue": []}, "processed_messages": []}

    def _save(self, data: Dict[str, Any]):
        temp_path = f"{self.storage_path}.tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(temp_path, self.storage_path)

    def publish(self, exchange: str, routing_key: str, message: Dict[str, Any]) -> bool:
        """
        Publishes a persistent event to the specified exchange.
        If BROKER_DOWN env var is set to 1, simulates broker connection failure.
        """
        if os.getenv("BROKER_DOWN", "0") == "1":
            log_line = {
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "service": "event_broker",
                "event": "publish_failure",
                "reason": "Broker unreachable (BROKER_DOWN=1)",
                "message_id": message.get("message_id")
            }
            logger.info(json.dumps(log_line))
            raise ConnectionError("Broker unreachable: Connection refused")

        data = self._load()
        msg_id = message.get("message_id") or str(uuid.uuid4())
        message["message_id"] = msg_id
        message["published_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        message["routing_key"] = routing_key
        message["attempts"] = message.get("attempts", 0)

        # Topic Routing Logic (exam.scheduled matches *.scheduled or exam.#)
        if exchange == "exam_events" and routing_key.startswith("exam."):
            data["queues"]["notifier_queue"].append(dict(message))
            data["queues"]["timetable_queue"].append(dict(message))

        self._save(data)

        log_line = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "service": "event_broker",
            "event": "message_published",
            "exchange": exchange,
            "routing_key": routing_key,
            "message_id": msg_id,
            "exam_id": message.get("exam_id")
        }
        logger.info(json.dumps(log_line))
        return True

    def pop_message(self, queue_name: str) -> Optional[Dict[str, Any]]:
        """Pops the next message from a queue for worker processing."""
        data = self._load()
        queue = data["queues"].get(queue_name, [])
        if not queue:
            return None
        msg = queue.pop(0)
        self._save(data)
        return msg

    def nack_requeue(self, queue_name: str, message: Dict[str, Any]):
        """Requeues a message for retry after temporary failure."""
        data = self._load()
        message["attempts"] = message.get("attempts", 0) + 1
        data["queues"].setdefault(queue_name, []).append(message)
        self._save(data)

    def send_to_dlq(self, source_queue: str, message: Dict[str, Any], reason: str):
        """Moves a malformed or repeatedly failed message to Dead-Letter Queue."""
        data = self._load()
        dlq_entry = {
            "message": message,
            "source_queue": source_queue,
            "reason": reason,
            "moved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        }
        data["queues"].setdefault("dead_letter_queue", []).append(dlq_entry)
        self._save(data)
        
        log_line = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "service": "event_broker",
            "event": "moved_to_dlq",
            "source_queue": source_queue,
            "message_id": message.get("message_id"),
            "reason": reason
        }
        logger.info(json.dumps(log_line))

    def get_dlq_messages(self) -> List[Dict[str, Any]]:
        data = self._load()
        return data["queues"].get("dead_letter_queue", [])

    def mark_processed(self, consumer_name: str, message_id: str) -> bool:
        """Checks and records processed message for idempotency."""
        data = self._load()
        key = f"{consumer_name}:{message_id}"
        processed = data.get("processed_messages", [])
        if key in processed:
            return False  # Already processed!
        processed.append(key)
        data["processed_messages"] = processed
        self._save(data)
        return True

broker = EventBroker()
