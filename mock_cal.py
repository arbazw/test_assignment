# curl:
# 1. Get availability
# curl 'http://127.0.0.1:8000/api/calendly/availability?date=2025-11-27&appointment_type=Consultation'


# 2. Book a slot
#curl -X POST 'http://127.0.0.1:8000/api/calendly/book' \
  # -H 'Content-Type: application/json' \
  # -d '{
  #   "date":"2025-11-27",
  #   "start_time":"09:00",
  #   "appointment_type":"Consultation",
  #   "patient":{"first_name":"Ali","last_name":"Khan","email":"ali@example.com","phone":"+911234567890"}
  # }'



from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from typing import List, Optional, Dict
from datetime import datetime, time, timedelta, date as date_type
import uuid

app = FastAPI(title="Calendly API")

CLINIC_OPEN = time(hour=9, minute=0)
CLINIC_CLOSE = time(hour=17, minute=0)

APPOINTMENT_TYPES: Dict[str, int] = {
    "Consultation": 30,
    "Follow-up": 15,
    "Long Consultation": 60,
}

BOOKINGS: Dict[str, List[Dict]] = {}


# --- Schemas ---
class AvailabilityRequest(BaseModel):
    date: str = Field(..., description="Date in YYYY-MM-DD format")
    appointment_type: str = Field(..., description="Appointment type name")


class Slot(BaseModel):
    start: str  
    end: str
    start_time: str 
    end_time: str


class AvailabilityResponse(BaseModel):
    date: str
    appointment_type: str
    duration_minutes: int
    available_slots: List[Slot]
    message: Optional[str] = None


class PatientInfo(BaseModel):
    first_name: str
    last_name: Optional[str] = ""
    email: Optional[str] = None
    phone: Optional[str] = None


class BookingRequest(BaseModel):
    date: str = Field(..., description="Date in YYYY-MM-DD format")
    start_time: str = Field(..., description="Start time in HH:MM (24h) format")
    appointment_type: str
    patient: PatientInfo


class BookingResponse(BaseModel):
    booking_id: str
    date: str
    appointment_type: str
    start: str
    end: str
    patient: PatientInfo
    message: Optional[str] = None

def parse_date(dstr: str) -> date_type:
    try:
        return datetime.strptime(dstr, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")


def parse_time(tstr: str) -> time:
    try:
        return datetime.strptime(tstr, "%H:%M").time()
    except ValueError:
        raise HTTPException(status_code=400, detail="time must be HH:MM in 24h format")


def make_datetime(d: date_type, t: time) -> datetime:
    return datetime.combine(d, t)


def overlaps(start1: datetime, end1: datetime, start2: datetime, end2: datetime) -> bool:
    # two intervals overlap if start1 < end2 and start2 < end1
    return (start1 < end2) and (start2 < end1)


def get_bookings_for_date(d: date_type) -> List[Dict]:
    key = d.isoformat()
    return BOOKINGS.get(key, [])


def store_booking(d: date_type, booking: Dict):
    key = d.isoformat()
    BOOKINGS.setdefault(key, []).append(booking)

def generate_available_slots(d: date_type, duration_minutes: int, step_minutes: int = 15) -> List[Slot]:
    open_dt = make_datetime(d, CLINIC_OPEN)
    close_dt = make_datetime(d, CLINIC_CLOSE)
    step = timedelta(minutes=step_minutes)
    dur = timedelta(minutes=duration_minutes)

    all_bookings = get_bookings_for_date(d)

    candidates: List[Slot] = []
    current = open_dt
    while current + dur <= close_dt:
        slot_start = current
        slot_end = current + dur
        conflict = False
        for b in all_bookings:
            if overlaps(slot_start, slot_end, b["start"], b["end"]):
                conflict = True
                break
        if not conflict:
            candidates.append(Slot(
                start=slot_start.isoformat(),
                end=slot_end.isoformat(),
                start_time=slot_start.strftime("%H:%M"),
                end_time=slot_end.strftime("%H:%M"),
            ))
        current += step

    return candidates

@app.get("/api/calendly/availability", response_model=AvailabilityResponse)
def availability(date: str = Query(..., description="YYYY-MM-DD"), appointment_type: str = Query(...)):
    d = parse_date(date)
    if appointment_type not in APPOINTMENT_TYPES:
        raise HTTPException(status_code=400, detail=f"unknown appointment_type. supported: {list(APPOINTMENT_TYPES.keys())}")
    duration = APPOINTMENT_TYPES[appointment_type]
    slots = generate_available_slots(d, duration)

    message = None
    if not slots:
        message = "No availability. Try another date or type."

    return AvailabilityResponse(
        date=d.isoformat(),
        appointment_type=appointment_type,
        duration_minutes=duration,
        available_slots=slots,
        message=message,
    )

@app.post("/api/calendly/book", response_model=BookingResponse)
def book(req: BookingRequest):
    d = parse_date(req.date)
    if req.appointment_type not in APPOINTMENT_TYPES:
        raise HTTPException(status_code=400, detail=f"unknown appointment_type. supported: {list(APPOINTMENT_TYPES.keys())}")

    duration = APPOINTMENT_TYPES[req.appointment_type]
    start_t = parse_time(req.start_time)
    start_dt = make_datetime(d, start_t)
    end_dt = start_dt + timedelta(minutes=duration)

    if start_dt.time() < CLINIC_OPEN or end_dt.time() > CLINIC_CLOSE:
        raise HTTPException(status_code=400, detail=f"Requested slot {req.start_time} + {duration}m is outside clinic hours {CLINIC_OPEN.strftime('%H:%M')}-{CLINIC_CLOSE.strftime('%H:%M')}")

    for b in get_bookings_for_date(d):
        if overlaps(start_dt, end_dt, b["start"], b["end"]):
            raise HTTPException(status_code=409, detail="Requested slot conflicts.")

    # Create booking
    booking_id = str(uuid.uuid4())
    booking = {
        "id": booking_id,
        "start": start_dt,
        "end": end_dt,
        "patient": req.patient.dict(),
        "appointment_type": req.appointment_type,
    }
    store_booking(d, booking)

    return BookingResponse(
        booking_id=booking_id,
        date=d.isoformat(),
        appointment_type=req.appointment_type,
        start=start_dt.isoformat(),
        end=end_dt.isoformat(),
        patient=req.patient,
        message="Booking confirmed",
    )


