import sys
import os
import csv
import json
import uuid
import time
import argparse
import logging
from datetime import datetime
import httpx

# Configure JSON Logger for CLI Client
logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("exams_cli_client")

DEFAULT_SCHEDULER_URL = os.getenv("SCHEDULER_URL", "http://localhost:8001")

def log_client_json(req_id: str, action: str, status_code: int, duration_ms: float, detail: str = "", extra: dict = None):
    log_line = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "service": "exams_cli_client",
        "request_id": req_id,
        "action": action,
        "status_code": status_code,
        "duration_ms": round(duration_ms, 2),
        "detail": detail
    }
    if extra:
        log_line.update(extra)
    logger.info(json.dumps(log_line))

def cmd_rooms(args):
    url = f"{args.url.rstrip('/')}/rooms"
    req_id = f"req-cli-{uuid.uuid4().hex[:8]}"
    start_t = time.perf_counter()
    
    try:
        with httpx.Client(timeout=args.timeout) as client:
            resp = client.get(url, headers={"X-Request-ID": req_id})
            duration_ms = (time.perf_counter() - start_t) * 1000
            
            if resp.status_code == 200:
                log_client_json(req_id, "rooms", 200, duration_ms, "Rooms listed successfully")
                print(f"Request ID: {req_id}")
                print("Available Rooms:")
                print(f"{'Room ID':<10} | {'Building':<15} | {'Capacity':<10}")
                print("-" * 42)
                for room in resp.json():
                    print(f"{room['id']:<10} | {room['building']:<15} | {room['capacity']:<10}")
            else:
                log_client_json(req_id, "rooms", resp.status_code, duration_ms, resp.text)
                print(f"[{req_id}] Error listing rooms: HTTP {resp.status_code} - {resp.text}")
    except httpx.RequestError as exc:
        duration_ms = (time.perf_counter() - start_t) * 1000
        log_client_json(req_id, "rooms", 0, duration_ms, "unknown: Connection error")
        print(f"[{req_id}] Result: unknown - Network error: {exc}")

def cmd_schedule(args):
    url = f"{args.url.rstrip('/')}/exams"
    req_id = f"req-cli-{uuid.uuid4().hex[:8]}"
    idempotency_key = args.key or f"key-{args.id}"
    
    payload = {
        "id": args.id,
        "course_code": args.course,
        "day": args.day,
        "start_hour": args.start,
        "end_hour": args.end,
        "students_count": args.students
    }
    
    headers = {
        "X-Request-ID": req_id,
        "Idempotency-Key": idempotency_key,
        "Content-Type": "application/json"
    }
    
    start_t = time.perf_counter()
    try:
        with httpx.Client(timeout=args.timeout) as client:
            resp = client.post(url, json=payload, headers=headers)
            duration_ms = (time.perf_counter() - start_t) * 1000
            
            if resp.status_code in (200, 201):
                data = resp.json()
                is_replayed = data.get("replayed", False)
                result_str = "replayed" if is_replayed else "new"
                log_client_json(req_id, "schedule", resp.status_code, duration_ms, f"Scheduled ({result_str})", {"exam_id": args.id, "result": result_str})
                
                print(f"Request ID    : {req_id}")
                print(f"Status        : {result_str.upper()} (HTTP {resp.status_code})")
                print(f"Exam ID       : {data.get('exam_id')}")
                print(f"Booked Room   : {data.get('booked_room', {}).get('id')} (Capacity: {data.get('booked_room', {}).get('capacity')})")
            elif resp.status_code == 422:
                err_data = resp.json()
                errs = err_data.get("errors", [err_data.get("detail", "Validation failed")])
                log_client_json(req_id, "schedule", 422, duration_ms, "Validation errors", {"errors": errs})
                print(f"Request ID    : {req_id}")
                print(f"Status        : REJECTED (HTTP 422 - Validation Errors)")
                for err in errs:
                    print(f"  - Error: {err}")
            else:
                log_client_json(req_id, "schedule", resp.status_code, duration_ms, resp.text)
                print(f"Request ID    : {req_id}")
                print(f"Status        : REJECTED (HTTP {resp.status_code})")
                print(f"Detail        : {resp.text}")
    except httpx.RequestError as exc:
        duration_ms = (time.perf_counter() - start_t) * 1000
        log_client_json(req_id, "schedule", 0, duration_ms, "unknown: Response lost or connection failed")
        print(f"Request ID    : {req_id}")
        print(f"Status        : UNKNOWN (Connection dropped / Response lost)")
        print(f"Detail        : {exc}")

def cmd_show(args):
    url = f"{args.url.rstrip('/')}/exams/{args.exam_id}"
    req_id = f"req-cli-{uuid.uuid4().hex[:8]}"
    start_t = time.perf_counter()
    
    try:
        with httpx.Client(timeout=args.timeout) as client:
            resp = client.get(url, headers={"X-Request-ID": req_id})
            duration_ms = (time.perf_counter() - start_t) * 1000
            
            if resp.status_code == 200:
                log_client_json(req_id, "show", 200, duration_ms, f"Shown exam {args.exam_id}")
                data = resp.json()
                print(f"Request ID    : {req_id}")
                print("Exam Details:")
                print(json.dumps(data, indent=2))
            else:
                log_client_json(req_id, "show", resp.status_code, duration_ms, resp.text)
                print(f"[{req_id}] Error: HTTP {resp.status_code} - {resp.text}")
    except httpx.RequestError as exc:
        duration_ms = (time.perf_counter() - start_t) * 1000
        log_client_json(req_id, "show", 0, duration_ms, "unknown: Connection error")
        print(f"[{req_id}] Result: unknown - Network error: {exc}")

def cmd_schedule_batch(args):
    url = f"{args.url.rstrip('/')}/exams"
    csv_path = args.csv_file
    
    if not os.path.exists(csv_path):
        print(f"Error: CSV file '{csv_path}' not found.")
        sys.exit(1)
        
    stats = {"new": 0, "replayed": 0, "rejected": 0, "unknown": 0}
    total_records = 0
    batch_start = time.perf_counter()
    
    print(f"Starting batch scheduling from '{csv_path}'...")
    print("=" * 80)
    print(f"{'Exam ID':<12} | {'Req ID':<18} | {'Status Code':<11} | {'Result':<10} | {'Latency (ms)':<12}")
    print("-" * 80)
    
    with open(csv_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_records += 1
            exam_id = row["id"].strip()
            course_code = row["course_code"].strip()
            day = row["day"].strip()
            start_hour = int(row["start_hour"])
            end_hour = int(row["end_hour"])
            students_count = int(row["students_count"])
            
            req_id = f"req-batch-{uuid.uuid4().hex[:8]}"
            idempotency_key = f"key-{exam_id}"
            
            payload = {
                "id": exam_id,
                "course_code": course_code,
                "day": day,
                "start_hour": start_hour,
                "end_hour": end_hour,
                "students_count": students_count
            }
            
            headers = {
                "X-Request-ID": req_id,
                "Idempotency-Key": idempotency_key,
                "Content-Type": "application/json"
            }
            
            start_t = time.perf_counter()
            try:
                with httpx.Client(timeout=args.timeout) as client:
                    resp = client.post(url, json=payload, headers=headers)
                    duration_ms = (time.perf_counter() - start_t) * 1000
                    sc = resp.status_code
                    
                    if sc in (200, 201):
                        res_data = resp.json()
                        is_replayed = res_data.get("replayed", False)
                        res_label = "replayed" if is_replayed else "new"
                        stats[res_label] += 1
                        log_client_json(req_id, "schedule-batch", sc, duration_ms, f"Batch item {exam_id} ({res_label})", {"exam_id": exam_id, "result": res_label})
                        print(f"{exam_id:<12} | {req_id:<18} | {sc:<11} | {res_label.upper():<10} | {duration_ms:<12.2f}")
                    else:
                        stats["rejected"] += 1
                        log_client_json(req_id, "schedule-batch", sc, duration_ms, f"Batch item {exam_id} rejected", {"exam_id": exam_id, "result": "rejected", "error": resp.text})
                        print(f"{exam_id:<12} | {req_id:<18} | {sc:<11} | {'REJECTED':<10} | {duration_ms:<12.2f}")
            except httpx.RequestError as exc:
                duration_ms = (time.perf_counter() - start_t) * 1000
                stats["unknown"] += 1
                log_client_json(req_id, "schedule-batch", 0, duration_ms, f"Batch item {exam_id} unknown state", {"exam_id": exam_id, "result": "unknown", "error": str(exc)})
                print(f"{exam_id:<12} | {req_id:<18} | {'UNKNOWN':<11} | {'UNKNOWN':<10} | {duration_ms:<12.2f}")
                
            time.sleep(0.02)
            
    total_batch_duration = (time.perf_counter() - batch_start) * 1000
    print("=" * 80)
    print("                  BATCH PROCESSING SUMMARY              ")
    print("=" * 80)
    print(f"Total Exam Requests Processed : {total_records}")
    print(f"New Exams Scheduled Successfully: {stats['new']}")
    print(f"Replayed (Idempotent Safe)     : {stats['replayed']}")
    print(f"Rejected (Conflict/Validation) : {stats['rejected']}")
    print(f"Unknown (Dropped/Connection)   : {stats['unknown']}")
    print(f"Total Batch Duration           : {total_batch_duration:.2f} ms")
    print("=" * 80)

def main():
    parser = argparse.ArgumentParser(description="Safe CLI Client for Exams Office (Lab 5)")
    parser.add_argument("--url", default=DEFAULT_SCHEDULER_URL, help="Exam Scheduler Service URL")
    parser.add_argument("--timeout", type=float, default=5.0, help="HTTP request timeout in seconds")
    
    subparsers = parser.add_subparsers(dest="command", required=True)
    
    # Command: rooms
    subparsers.add_parser("rooms", help="List available rooms")
    
    # Command: schedule
    p_sched = subparsers.add_parser("schedule", help="Schedule a single exam")
    p_sched.add_argument("--id", required=True, help="Exam ID (e.g., EXAM-101)")
    p_sched.add_argument("--course", required=True, help="Course code (e.g., BSWE4123)")
    p_sched.add_argument("--day", required=True, help="Day (YYYY-MM-DD)")
    p_sched.add_argument("--start", type=int, required=True, help="Start hour (8-20)")
    p_sched.add_argument("--end", type=int, required=True, help="End hour (8-20)")
    p_sched.add_argument("--students", type=int, required=True, help="Student count")
    p_sched.add_argument("--key", help="Optional custom Idempotency-Key")
    
    # Command: show
    p_show = subparsers.add_parser("show", help="Show exam details")
    p_show.add_argument("exam_id", help="Exam ID to query")
    
    # Command: schedule-batch
    p_batch = subparsers.add_parser("schedule-batch", help="Schedule batch of exams from CSV file")
    p_batch.add_argument("csv_file", help="Path to CSV file containing exams")
    
    args = parser.parse_args()
    
    if args.command == "rooms":
        cmd_rooms(args)
    elif args.command == "schedule":
        cmd_schedule(args)
    elif args.command == "show":
        cmd_show(args)
    elif args.command == "schedule-batch":
        cmd_schedule_batch(args)

if __name__ == "__main__":
    main()
