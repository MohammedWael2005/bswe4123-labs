import os
import time
import uuid
import random
import logging
from datetime import date, datetime
from typing import List, Dict, Optional
from fastapi import FastAPI, Request, Response, HTTPException, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator, field_validator

# ---------------------------------------------------------
# Configure JSON Logger
# ---------------------------------------------------------
logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("room_booking_service")

app = FastAPI(
    title="Campus Room Booking Service (Lab 4 Observable)",
    description="Room Booking API backend with validation, JSON logging, and failure simulation.",
    version="2.0.0"
)

# ---------------------------------------------------------
# Environment Config & Middlewares
# ---------------------------------------------------------
DELAY = float(os.getenv("DELAY", "0.0"))
FAILURE_RATE = float(os.getenv("FAILURE_RATE", "0.0"))  # e.g., 0.3 for 30% failure rate

@app.middleware("http")
async def request_id_and_logging_middleware(request: Request, call_next):
    # Extract or generate Request ID
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = req_id
    
    start_time = time.perf_counter()
    
    # Optional Simulated Delay
    if DELAY > 0:
        time.sleep(DELAY)
        
    # Simulated Failure Rate (Step 4 Requirement)
    if FAILURE_RATE > 0 and request.url.path.startswith("/bookings") and request.method == "PUT":
        if random.random() < FAILURE_RATE:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            log_line = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "service": "room_booking_service",
                "request_id": req_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": 500,
                "duration_ms": duration_ms,
                "event": "simulated_failure"
            }
            logger.info(log_line)
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={
                    "request_id": req_id,
                    "status_code": 500,
                    "detail": "Simulated Room Booking Service internal error"
                },
                headers={"X-Request-ID": req_id}
            )

    try:
        response: Response = await call_next(request)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        response.headers["X-Request-ID"] = req_id
        
        log_line = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "service": "room_booking_service",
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
            "service": "room_booking_service",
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
# Custom Exception Handlers (Unified JSON Format)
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
# Data Models with Strict Validation
# ---------------------------------------------------------
class Room(BaseModel):
    id: str = Field(..., pattern=r"^[A-Z][0-9]{3}$", examples=["B205", "R101", "C301"])
    building: str = Field(..., min_length=1, examples=["Building A"])
    capacity: int = Field(..., gt=0, le=500, examples=[30])

class BookingIn(BaseModel):
    room_id: str = Field(..., pattern=r"^[A-Z][0-9]{3}$", examples=["B205"])
    day: str = Field(..., examples=["2026-12-10"])
    start_hour: int = Field(..., ge=8, le=20)
    end_hour: int = Field(..., ge=8, le=20)
    purpose: str = Field(..., min_length=1, max_length=200)

    @field_validator("day")
    @classmethod
    def validate_day_not_past(cls, v: str) -> str:
        try:
            parsed_date = date.fromisoformat(v)
        except ValueError:
            # Also allow weekday names for backward compatibility if present, but check iso format
            valid_days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
            if v in valid_days:
                return v
            raise ValueError("day must be in YYYY-MM-DD format or a valid day name")
        if parsed_date < date.today():
            raise ValueError("day must not be in the past")
        return v

    @model_validator(mode="after")
    def end_after_start(self):
        if self.end_hour <= self.start_hour:
            raise ValueError("end_hour must be greater than start_hour")
        return self

class Booking(BookingIn):
    id: str

# ---------------------------------------------------------
# In-Memory Database Store
# ---------------------------------------------------------
rooms: Dict[str, Room] = {
    "R101": Room(id="R101", building="Building A", capacity=30),
    "B205": Room(id="B205", building="Building B", capacity=50),
    "C301": Room(id="C301", building="Building C", capacity=120),
}

bookings: Dict[str, Booking] = {}

# ---------------------------------------------------------
# Helper Functions & Endpoints
# ---------------------------------------------------------
def overlaps(a: BookingIn, b: BookingIn) -> bool:
    return (
        a.room_id == b.room_id
        and a.day == b.day
        and a.start_hour < b.end_hour
        and b.start_hour < a.end_hour
    )

@app.get("/rooms", response_model=List[Room])
def list_rooms():
    return list(rooms.values())

@app.get("/rooms/{room_id}", response_model=Room)
def get_room(room_id: str):
    if room_id not in rooms:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Room '{room_id}' not found")
    return rooms[room_id]

@app.get("/bookings", response_model=List[Booking])
def list_bookings():
    return list(bookings.values())

@app.put("/bookings/{booking_id}", response_model=Booking)
def put_booking(booking_id: str, data: BookingIn, response: Response):
    existing = bookings.get(booking_id)
    if existing is not None:
        if BookingIn(**existing.model_dump(exclude={"id"})) == data:
            response.status_code = status.HTTP_200_OK
            return existing
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Booking id '{booking_id}' is already used for a different booking"
        )

    if data.room_id not in rooms:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room '{data.room_id}' not found"
        )

    for other in bookings.values():
        if overlaps(data, other):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Room '{data.room_id}' is already booked during {data.start_hour}:00-{data.end_hour}:00 on {data.day}"
            )

    booking = Booking(id=booking_id, **data.model_dump())
    bookings[booking_id] = booking
    response.status_code = status.HTTP_201_CREATED
    return booking

@app.get("/bookings/{booking_id}", response_model=Booking)
def get_booking(booking_id: str):
    if booking_id not in bookings:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Booking '{booking_id}' not found")
    return bookings[booking_id]

@app.delete("/bookings/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_booking(booking_id: str):
    if booking_id not in bookings:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Booking '{booking_id}' not found")
    del bookings[booking_id]
