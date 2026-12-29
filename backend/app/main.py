import asyncio
from contextlib import asynccontextmanager, suppress
from app.database import SessionLocal
from app.services.call_worker import run
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from app.config import settings
from app.utils.response import success_response, error_response
from app.routers import routing, auth, vehicles, gps, sensors, accidents, contacts, hospitals, hospital_web, calls
from app.routers import ambulances, ambulance_drivers, ambulance_duty, ambulance_dispatch, ambulance_gps, ambulance_tracking, ambulance_stream
import firebase_admin
from firebase_admin import credentials
import os

# Initialize Firebase Admin SDK
if settings.FIREBASE_SERVICE_ACCOUNT_PATH and os.path.exists(settings.FIREBASE_SERVICE_ACCOUNT_PATH):
    try:
        cred = credentials.Certificate(settings.FIREBASE_SERVICE_ACCOUNT_PATH)
        firebase_admin.initialize_app(cred, {"httpTimeout": 6})
        print("Firebase Admin SDK initialized successfully.")
    except Exception as e:
        print("Firebase Admin initialization failed")
else:
    print("Firebase Service Account path not found. Push notifications will be disabled.")

from app.services.ambulance_route_scheduler import (
    shutdown_routing_scheduler,
)


@asynccontextmanager
async def lifespan(app):
    worker = asyncio.create_task(run(SessionLocal))
    try:
        yield
    finally:
        try:
            await shutdown_routing_scheduler()
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker


app = FastAPI(
    lifespan=lifespan,
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Accident Avoidance System with Crash Detection and GPS Notification Backend API"
)

# Enable CORS for Android client & ESP32 hardware requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
app.include_router(auth.router)
app.include_router(vehicles.router)
app.include_router(gps.router)
app.include_router(sensors.router)
app.include_router(accidents.router)
app.include_router(contacts.router)
app.include_router(hospitals.router)
app.include_router(ambulances.router)
app.include_router(ambulance_drivers.router)
app.include_router(ambulance_duty.router)
app.include_router(ambulance_dispatch.router)
app.include_router(ambulance_gps.router)
app.include_router(ambulance_tracking.router)
app.include_router(ambulance_stream.router)
app.include_router(hospital_web.router)
app.include_router(calls.router)
app.include_router(routing.router)


# Custom Validation Exception Handler to match unified JSON API response standard
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    first_error = errors[0]["msg"] if errors else "Invalid request data"
    return error_response(
        code="VALIDATION_ERROR",
        message=first_error,
        status_code=422
    )

@app.get("/")
def read_root():
    return success_response(
        data={
            "app_name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "status": "online",
            "documentation": "/docs"
        },
        message="AccidentGuard Backend API is running successfully!"
    )
