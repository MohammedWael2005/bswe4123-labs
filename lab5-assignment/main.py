import os
import time
import uuid
import logging
from datetime import date, datetime
from typing import List, Dict, Optional, Any
import httpx
from fastapi import FastAPI, Request, Response, HTTPException, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator, field_validator

# ---------------------------------------------------------
# Configure JSON Logger
# ---------------------------------------------------------
logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("exam_scheduler_service")

app = FastAPI(
    title="Exam Scheduler Service (Lab 5 Safe & Idempotent)",
    description="Exam Scheduler API with Idempotency-Key support, request-id propagation, and CLI integration.",
    version="3.0.0"
)

# ---------------------------------------------------------
# Environment Variables
# ---------------------------------------------------------
ROOM_SERVICE_URL = os.getenv("ROOM_SERVICE_URL", "http://localhost:8000")
TIMEOUT = float(os.getenv("TIMEOUT", "2.0"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))

# ---------------------------------------------------------
# In-Memory Idempotency Store
# ---------------------------------------------------------
# Structure: idempotency_key -> {"payload": dict, "status_code": int, "response_data": dict}
idempotency_store: Dict[str, Dict[str, Any]] = {}

# Store for scheduled exams for easy lookup via `GET /exams/{exam_id}`
scheduled_exams: Dict[str, Dict[str, Any]] = {}

# ---------------------------------------------------------
# Request ID & Logging Middleware
# ---------------------------------------------------------
@app.middleware("http")
async def request_id_and_logging_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = req_id
    start_time = time.perf_counter()

    try:
        response: Response = await call_next(request)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        response.headers["X-Request-ID"] = req_id
        
        log_line = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "exam_scheduler_service",
            "request_id": req_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms
        }
        logger.info(log_line)
        return response
    except Exception as exc:
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        log_line = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "exam_scheduler_service",
            "request_id": req_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": 500,
            "duration_ms": duration_ms,
            "error": str(exc)
        }
        logger.info(log_line)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"request_id": req_id, "status_code": 500, "detail": str(exc)},
            headers={"X-Request-ID": req_id}
        )

# ---------------------------------------------------------
# Custom Exception Handlers
# ---------------------------------------------------------
@app.exception_handler(HTTPException)
async def custom_http_exception_handler(request: Request, exc: HTTPException):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "request_id": req_id,
            "status_code": exc.status_code,
            "detail": exc.detail
        },
        headers={"X-Request-ID": req_id}
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    errors = []
    for err in exc.errors():
        loc = " -> ".join([str(x) for x in err.get("loc", []) if x != "body"])
        msg = err.get("msg", "Invalid value")
        errors.append(f"{loc}: {msg}" if loc else msg)
        
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "request_id": req_id,
            "status_code": 422,
            "detail": "Input validation failed",
            "errors": errors
        },
        headers={"X-Request-ID": req_id}
    )

# ---------------------------------------------------------
# Pydantic Data Models
# ---------------------------------------------------------
class ExamRequest(BaseModel):
    id: str = Field(..., pattern=r"^[A-Z0-9\-]{3,20}$", examples=["EXAM-101"])
    course_code: str = Field(..., pattern=r"^[A-Z]{3,4}[0-9]{4}$", examples=["BSWE4123"])
    day: str = Field(..., examples=["2026-12-10"])
    start_hour: int = Field(..., ge=8, le=20)
    end_hour: int = Field(..., ge=8, le=20)
    students_count: int = Field(..., gt=0, le=500, examples=[30])

    @field_validator("day")
    @classmethod
    def validate_day_not_past(cls, v: str) -> str:
        try:
            parsed_date = date.fromisoformat(v)
            if parsed_date < date.today():
                raise ValueError("day must not be in the past")
        except ValueError as e:
            valid_days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
            if v in valid_days:
                return v
            if "past" in str(e):
                raise ValueError("day must not be in the past")
            raise ValueError("day must be in YYYY-MM-DD format or a valid day name")
        return v

    @model_validator(mode="after")
    def end_after_start(self):
        if self.end_hour <= self.start_hour:
            raise ValueError("end_hour must be greater than start_hour")
        return self

# ---------------------------------------------------------
# Helper: Outgoing Requests with Retry & Propagated Request ID
# ---------------------------------------------------------
def call_room_service_with_retry(
    method: str,
    path: str,
    req_id: str,
    json_data: Optional[Dict[str, Any]] = None
) -> httpx.Response:
    url = f"{ROOM_SERVICE_URL.rstrip('/')}{path}"
    headers = {"X-Request-ID": req_id, "Content-Type": "application/json"}
    
    last_exception = None
    last_response = None
    
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                if method.upper() == "GET":
                    resp = client.get(url, headers=headers)
                elif method.upper() == "PUT":
                    resp = client.put(url, headers=headers, json=json_data)
                elif method.upper() == "POST":
                    resp = client.post(url, headers=headers, json=json_data)
                else:
                    raise ValueError(f"Unsupported method {method}")
                
                if resp.status_code in [200, 201, 204, 404, 409, 422]:
                    return resp
                
                last_response = resp
                log_retry = {
                    "timestamp": datetime.utcnow().isoformat() + "Z",
                    "service": "exam_scheduler_service",
                    "request_id": req_id,
                    "event": "retry_attempt",
                    "attempt": attempt,
                    "max_retries": MAX_RETRIES,
                    "reason": f"Room Booking Service returned status {resp.status_code}"
                }
                logger.info(log_retry)
                
        except httpx.TimeoutException as exc:
            last_exception = exc
            log_retry = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "exam_scheduler_service",
                "request_id": req_id,
                "event": "retry_attempt",
                "attempt": attempt,
                "max_retries": MAX_RETRIES,
                "reason": f"Timeout exception after {TIMEOUT}s"
            }
            logger.info(log_retry)
        except httpx.ConnectError as exc:
            last_exception = exc
            log_retry = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "exam_scheduler_service",
                "request_id": req_id,
                "event": "retry_attempt",
                "attempt": attempt,
                "max_retries": MAX_RETRIES,
                "reason": f"Connection refused to {url}"
            }
            logger.info(log_retry)
        except Exception as exc:
            last_exception = exc
            log_retry = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "exam_scheduler_service",
                "request_id": req_id,
                "event": "retry_attempt",
                "attempt": attempt,
                "max_retries": MAX_RETRIES,
                "reason": str(exc)
            }
            logger.info(log_retry)

        if attempt < MAX_RETRIES:
            time.sleep(0.5 * (2 ** (attempt - 1)))

    if isinstance(last_exception, httpx.TimeoutException):
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"Room Booking Service timed out after {MAX_RETRIES} attempts"
        )
    elif isinstance(last_exception, httpx.ConnectError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Room Booking Service is unreachable (Connection Refused)"
        )
    elif last_response is not None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Room Booking Service failed with status {last_response.status_code} after {MAX_RETRIES} attempts"
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to communicate with Room Booking Service"
        )

# ---------------------------------------------------------
# Endpoints
# ---------------------------------------------------------
@app.get("/config")
def get_config():
    return {
        "room_service_url": ROOM_SERVICE_URL,
        "timeout": TIMEOUT,
        "max_retries": MAX_RETRIES
    }

@app.get("/rooms")
def list_rooms(request: Request):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    resp = call_room_service_with_retry("GET", "/rooms", req_id)
    if resp.status_code == 200:
        return resp.json()
    raise HTTPException(status_code=resp.status_code, detail=resp.text)

@app.get("/exams/{exam_id}")
def get_exam(exam_id: str, request: Request):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    if exam_id in scheduled_exams:
        return scheduled_exams[exam_id]
    
    # Try fetching booking from room service
    booking_id = f"booking-exam-{exam_id}"
    resp = call_room_service_with_retry("GET", f"/bookings/{booking_id}", req_id)
    if resp.status_code == 200:
        booking = resp.json()
        return {
            "exam_id": exam_id,
            "booking_id": booking["id"],
            "room_id": booking["room_id"],
            "day": booking["day"],
            "start_hour": booking["start_hour"],
            "end_hour": booking["end_hour"],
            "purpose": booking["purpose"]
        }
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Exam '{exam_id}' not found")

@app.post("/exams", status_code=status.HTTP_201_CREATED)
def schedule_exam(exam: ExamRequest, request: Request, response: Response):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    idempotency_key = request.headers.get("Idempotency-Key") or request.headers.get("X-Idempotency-Key")

    current_payload = exam.model_dump()

    # --- Step 2 Idempotency Key Handling ---
    if idempotency_key:
        if idempotency_key in idempotency_store:
            stored = idempotency_store[idempotency_key]
            # Check if payload matches
            if stored["payload"] == current_payload:
                # Return exact stored response with replayed indicator
                response.status_code = stored.get("status_code", 200)
                replayed_resp = dict(stored["response_data"])
                replayed_resp["replayed"] = True
                replayed_resp["request_id"] = req_id
                return replayed_resp
            else:
                # Key reused with different payload -> 422 Unprocessable Entity
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Idempotency key reused with different request payload"
                )

    # 1. Fetch available rooms
    rooms_resp = call_room_service_with_retry("GET", "/rooms", req_id)
    if rooms_resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to retrieve room list from Room Booking Service"
        )

    all_rooms = rooms_resp.json()
    suitable_rooms = [r for r in all_rooms if r["capacity"] >= exam.students_count]
    if not suitable_rooms:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No rooms available with capacity >= {exam.students_count}"
        )

    suitable_rooms.sort(key=lambda r: r["capacity"])
    booking_id = f"booking-exam-{exam.id}"
    booking_payload = {
        "room_id": "",
        "day": exam.day,
        "start_hour": exam.start_hour,
        "end_hour": exam.end_hour,
        "purpose": f"Exam for course {exam.course_code} ({exam.id})"
    }

    last_booking_error = None

    for room in suitable_rooms:
        booking_payload["room_id"] = room["id"]
        resp = call_room_service_with_retry("PUT", f"/bookings/{booking_id}", req_id, json_data=booking_payload)
        
        if resp.status_code in (200, 201):
            res_data = {
                "message": "Exam scheduled successfully",
                "request_id": req_id,
                "exam_id": exam.id,
                "course_code": exam.course_code,
                "booked_room": room,
                "booking_details": resp.json(),
                "replayed": False
            }
            scheduled_exams[exam.id] = res_data
            
            # Save in idempotency store if key was provided
            if idempotency_key:
                idempotency_store[idempotency_key] = {
                    "payload": current_payload,
                    "status_code": status.HTTP_201_CREATED,
                    "response_data": res_data
                }
            return res_data
            
        elif resp.status_code == 409:
            last_booking_error = resp.json().get("detail", "Room conflict")
            continue
        elif resp.status_code == 422:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=resp.json().get("detail", "Invalid booking payload")
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Room Booking Service returned status {resp.status_code}"
            )

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"No free room found for capacity {exam.students_count}. Last error: {last_booking_error}"
    )
