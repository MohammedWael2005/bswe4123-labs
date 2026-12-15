import os
import sys
import time
import subprocess
import json
import httpx

from broker import broker
from notifier import process_notifier_messages, OUTBOX_PATH
from timetable_consumer import process_timetable_messages, TIMETABLE_PATH, load_timetable

def main():
    print("==================================================")
    print("      LAB 6 AUTOMATED EVENT-DRIVEN SIMULATION     ")
    print("==================================================")
    
    cwd = "/workspace/scratch/lab6"
    
    # Reset storage files
    storage_file = os.getenv("BROKER_STORAGE_PATH", "/workspace/scratch/lab6/broker_storage.json")
    for f in [storage_file, OUTBOX_PATH, TIMETABLE_PATH]:
        if os.path.exists(f):
            os.remove(f)
            
    broker._ensure_storage()

    # 1. Start Services
    env_room = os.environ.copy()
    p_room = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "room_booking_service:app", "--port", "8000"],
        cwd=cwd, env=env_room, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    
    env_sched = os.environ.copy()
    env_sched["ROOM_SERVICE_URL"] = "http://localhost:8000"
    p_sched = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--port", "8001"],
        cwd=cwd, env=env_sched, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    
    time.sleep(3)  # Wait for servers to boot
    
    # 2. Run Batch Scheduling (Publishing ~30 events)
    print("\n--- Step 1: Scheduling Batch of 32 Exams via CLI Client ---")
    res = subprocess.run([sys.executable, "exams.py", "schedule-batch", "exams.csv"], cwd=cwd, capture_output=True, text=True)
    print(res.stdout)
    
    # 3. Inject 1 Malformed Message into broker to test DLQ
    broker.publish("exam_events", "exam.scheduled", {"message_id": "malformed-msg-99", "event_type": "exam.scheduled"})

    # 4. Run Worker 1 & Worker 2 with 30% Failure Rate, stopping Worker 2 halfway
    print("\n--- Step 2: Processing Notifier Queue (Worker 1 & Worker 2 with 30% Failure Rate) ---")
    
    # Worker 1 processes 10 messages
    os.environ["WORKER_NAME"] = "worker-1"
    os.environ["FAILURE_RATE"] = "0.3"
    process_notifier_messages(single_run=True, max_messages=10)

    # Worker 2 processes 5 messages then stops (Simulating Worker stopping halfway)
    print("Worker 2 started, processing 5 messages then stopping halfway...")
    os.environ["WORKER_NAME"] = "worker-2"
    process_notifier_messages(single_run=True, max_messages=5)
    print("Worker 2 STOPPED.")

    # Worker 1 takes over remaining messages
    print("Worker 1 taking over remaining queued messages...")
    os.environ["WORKER_NAME"] = "worker-1"
    process_notifier_messages(single_run=True, max_messages=50)

    # 5. Run Timetable Consumer
    print("\n--- Step 3: Processing Timetable Queue ---")
    process_timetable_messages(single_run=True, max_messages=50)

    # 6. Analyze Results & Print Report Stats
    print("\n==================================================")
    print("              LAB 6 EXPERIMENT STATS              ")
    print("==================================================")
    
    # Parse Outbox
    w1_count = 0
    w2_count = 0
    outbox_entries = []
    if os.path.exists(OUTBOX_PATH):
        with open(OUTBOX_PATH, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    item = json.loads(line)
                    outbox_entries.append(item)
                    if item.get("worker") == "worker-1":
                        w1_count += 1
                    elif item.get("worker") == "worker-2":
                        w2_count += 1

    print(f"Emails Sent by Worker 1 : {w1_count}")
    print(f"Emails Sent by Worker 2 : {w2_count} (Stopped halfway)")
    print(f"Total Emails Sent       : {len(outbox_entries)}")

    # Parse DLQ
    dlq_messages = broker.get_dlq_messages()
    print(f"\nMessages in Dead-Letter Queue (DLQ): {len(dlq_messages)}")
    for i, dlq in enumerate(dlq_messages, 1):
        print(f"  [{i}] Message ID: {dlq['message'].get('message_id')} | Reason: {dlq.get('reason')}")

    # Parse Timetable
    timetable = load_timetable()
    total_timetable_exams = sum(len(exams) for exams in timetable.values())
    exam_ids = [e["exam_id"] for day in timetable.values() for e in day]
    unique_exam_ids = set(exam_ids)
    
    print(f"\nTotal Exams in Timetable JSON : {total_timetable_exams}")
    print(f"Unique Exams in Timetable JSON: {len(unique_exam_ids)}")
    print(f"Every Exam Appears Exactly Once: {len(exam_ids) == len(unique_exam_ids)}")

    # Clean shutdown
    p_sched.terminate()
    p_room.terminate()
    print("\n==================================================")
    print("      LAB 6 AUTOMATED SIMULATION COMPLETE         ")
    print("==================================================")

if __name__ == "__main__":
    main()
