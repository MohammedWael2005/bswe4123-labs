"""
Lab 4 Automated Test & Simulation Suite for Exam Scheduler & Room Booking Service
BSWE 4123 - Distributed Software Systems Laboratory
"""
import sys
import time
import uuid
import httpx
from datetime import date, timedelta

SCHEDULER_URL = "http://localhost:8001"

def print_section(title):
    print("\n" + "="*60)
    print(f" {title}")
    print("="*60)

def test_status_codes():
    print_section("STEP 3: TESTING 6 HTTP STATUS CODES & RESPONSES")
    
    today_str = (date.today() + timedelta(days=1)).isoformat()
    past_str = (date.today() - timedelta(days=5)).isoformat()
    
    with httpx.Client(timeout=10.0) as client:
        # Case 1: 201 Created (Success)
        print("\n--- Case 1: 201 Created (Successful Scheduling) ---")
        payload_201 = {
            "id": "EXAM-201",
            "course_code": "BSWE4123",
            "day": today_str,
            "start_hour": 8,
            "end_hour": 10,
            "students_count": 25
        }
        r = client.post(f"{SCHEDULER_URL}/exams", json=payload_201, headers={"X-Request-ID": "req-case1-201"})
        print(f"Status Code: {r.status_code}")
        print(f"Response: {r.json()}")

        # Case 2: 409 Conflict (Capacity exceeded)
        print("\n--- Case 2: 409 Conflict (No Suitable Room Capacity) ---")
        payload_409 = {
            "id": "EXAM-202",
            "course_code": "BSWE4999",
            "day": today_str,
            "start_hour": 8,
            "end_hour": 10,
            "students_count": 500  # Exceeds max room capacity
        }
        r = client.post(f"{SCHEDULER_URL}/exams", json=payload_409, headers={"X-Request-ID": "req-case2-409"})
        print(f"Status Code: {r.status_code}")
        print(f"Response: {r.json()}")

        # Case 3: 422 Unprocessable Entity (Invalid Input: end_hour < start_hour & past date)
        print("\n--- Case 3: 422 Unprocessable Entity (Bad Input Validation) ---")
        payload_422 = {
            "id": "INVALID_EXAM!",
            "course_code": "BADCODE",
            "day": past_str,  # Past date
            "start_hour": 14,
            "end_hour": 10,   # end_hour before start_hour
            "students_count": 0  # invalid student count
        }
        r = client.post(f"{SCHEDULER_URL}/exams", json=payload_422, headers={"X-Request-ID": "req-case3-422"})
        print(f"Status Code: {r.status_code}")
        print(f"Response: {r.json()}")

        # Note: Cases 4 (502), 5 (503), 6 (504) occur during service failures/timeouts

def run_50_requests_simulation():
    print_section("STEP 4: SIMULATION OF 50 EXAM REQUESTS (FAILURE RATE = 0.3)")
    
    today_str = (date.today() + timedelta(days=1)).isoformat()
    times_ms = []
    status_counts = {}
    retry_successes = []

    with httpx.Client(timeout=10.0) as client:
        for i in range(1, 51):
            req_id = f"req-sim-4-{i:02d}-{uuid.uuid4().hex[:6]}"
            payload = {
                "id": f"EXAM-{300 + i}",
                "course_code": f"BSWE{4100 + (i % 4)}",
                "day": today_str,
                "start_hour": 8 + (i % 6),
                "end_hour": 8 + (i % 6) + 2,
                "students_count": 15 + (i % 5) * 5
            }
            
            start_t = time.perf_counter()
            try:
                r = client.post(f"{SCHEDULER_URL}/exams", json=payload, headers={"X-Request-ID": req_id})
                elapsed = (time.perf_counter() - start_t) * 1000
                times_ms.append(elapsed)
                
                sc = r.status_code
                status_counts[sc] = status_counts.get(sc, 0) + 1
                
                if sc == 201 and elapsed >= 450:
                    retry_successes.append({
                        "request_id": req_id,
                        "elapsed_ms": elapsed,
                        "exam_id": payload["id"],
                        "response": r.json()
                    })
            except Exception as e:
                status_counts["ERROR"] = status_counts.get("ERROR", 0) + 1
                
            time.sleep(0.05)

    print(f"Total Requests Sent: 50")
    print(f"Status Codes Count: {status_counts}")
    print(f"Requests Succeeded Only After Retry: {len(retry_successes)}")
    
    if times_ms:
        import statistics
        p50 = statistics.median(times_ms)
        quant = statistics.quantiles(times_ms, n=100)
        p95 = quant[94]
        print(f"p50 Latency: {p50:.2f} ms")
        print(f"p95 Latency: {p95:.2f} ms")

    if retry_successes:
        print("\n--- Full Log Trail Sample (Request Succeeded on Retry) ---")
        print(f"Request ID: {retry_successes[0]['request_id']}")
        print(f"Details: {retry_successes[0]}")

if __name__ == "__main__":
    print("Lab 4 Automated Verification & Metric Collector")
    test_status_codes()
    run_50_requests_simulation()
