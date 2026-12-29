import asyncio
import logging

from fastapi import (
    APIRouter,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
)

from fastapi.security import HTTPAuthorizationCredentials
from starlette.concurrency import run_in_threadpool

from app.database import SessionLocal

from app.dependencies import (
    get_current_user,
    get_current_hospital,
)

from app.routers.ambulance_tracking import (
    active_dispatch,
    resolve_rescue,
    can_track_user,
    can_track_hospital,
    can_track_driver,
    tracking_snapshot,
)

router = APIRouter(tags=["Ambulance Live Stream"])

logger = logging.getLogger(__name__)

STREAM_INTERVAL = 5
SEND_TIMEOUT = 10
MAX_CONNECTIONS_PER_WORKER = 100

active_connections = 0


def read_credentials(websocket):

    header = websocket.headers.get(
        "authorization", ""
    )

    scheme, separator, token = header.partition(" ")

    if (
        not separator
        or scheme.lower() != "bearer"
        or not token.strip()
    ):
        return None

    return HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials=token.strip(),
    )


def authorized_snapshot(
    credentials,
    dispatch_id,
    role,
):

    # Use a fresh database session for every update.
    # Never hold a connection for the socket lifetime.

    with SessionLocal() as db:

        try:

            if role == "hospital":

                account = get_current_hospital(
                    credentials=credentials,
                    db=db,
                )

            else:

                account = get_current_user(
                    credentials=credentials,
                    db=db,
                )

        except HTTPException:

            return "UNAUTHORIZED", None

        dispatch = (active_dispatch(db, dispatch_id) if role == "driver"
                    else resolve_rescue(db, dispatch_id))

        if dispatch is None:
            return "NOT_AVAILABLE", None

        if role == "hospital":

            allowed = can_track_hospital(
                dispatch, account
            )

        elif role == "driver":

            allowed = can_track_driver(
                db, dispatch, account
            )

        elif role == "user":

            allowed = can_track_user(
                db, dispatch, account.id
            )

        else:

            allowed = False

        if not allowed:
            return "NOT_AVAILABLE", None

        return (
            "OK",
            tracking_snapshot(db, dispatch, dispatch_id),
        )


async def close_safely(
    websocket,
    code,
):

    try:

        await websocket.close(code=code)

    except (RuntimeError, WebSocketDisconnect):

        pass


async def send_event(
    websocket,
    event,
    data=None,
):

    payload = {"event": event}

    if data is not None:
        payload["data"] = data

    await asyncio.wait_for(
        websocket.send_json(payload),
        timeout=SEND_TIMEOUT,
    )


async def stream_rescue(
    websocket,
    dispatch_id,
    role,
):

    global active_connections

    credentials = read_credentials(websocket)

    if credentials is None:

        await close_safely(websocket, 4401)

        return

    if dispatch_id <= 0:

        await close_safely(websocket, 4404)

        return

    if active_connections >= MAX_CONNECTIONS_PER_WORKER:

        await close_safely(websocket, 1013)

        return

    active_connections += 1

    try:

        status, snapshot = await run_in_threadpool(
            authorized_snapshot,
            credentials,
            dispatch_id,
            role,
        )

        if status != "OK":

            await close_safely(
                websocket,
                4401
                if status == "UNAUTHORIZED"
                else 4404,
            )

            return

        await websocket.accept()

        await send_event(
            websocket,
            "tracking.snapshot",
            snapshot,
        )

        while True:

            try:

                message = await asyncio.wait_for(
                    websocket.receive(),
                    timeout=STREAM_INTERVAL,
                )

                if message["type"] == "websocket.disconnect":
                    return

                # This is a server-to-client tracking stream.
                # Client application messages are not accepted.

                await close_safely(
                    websocket, 1008
                )

                return

            except asyncio.TimeoutError:

                pass

            status, snapshot = await run_in_threadpool(
                authorized_snapshot,
                credentials,
                dispatch_id,
                role,
            )

            if status == "UNAUTHORIZED":

                await send_event(
                    websocket,
                    "tracking.authentication_expired",
                )

                await close_safely(
                    websocket, 4401
                )

                return

            if status == "NOT_AVAILABLE":

                # Do not disclose whether the rescue ended
                # or the viewer's permission was revoked.

                await send_event(
                    websocket,
                    "tracking.unavailable",
                )

                await close_safely(
                    websocket, 4404
                )

                return

            await send_event(
                websocket,
                "tracking.update",
                snapshot,
            )

    except WebSocketDisconnect:

        pass

    except asyncio.TimeoutError:

        await close_safely(
            websocket, 1013
        )

    except asyncio.CancelledError:

        raise

    except Exception:

        logger.error(
            "Ambulance tracking stream failed"
        )

        await close_safely(
            websocket, 1011
        )

    finally:

        active_connections -= 1


@router.websocket(
    "/ws/users/rescues/{dispatch_id}/tracking"
)
async def user_tracking_stream(
    websocket: WebSocket,
    dispatch_id: int,
):

    await stream_rescue(
        websocket,
        dispatch_id,
        "user",
    )


@router.websocket(
    "/ws/hospitals/dispatches/{dispatch_id}/tracking"
)
async def hospital_tracking_stream(
    websocket: WebSocket,
    dispatch_id: int,
):

    await stream_rescue(
        websocket,
        dispatch_id,
        "hospital",
    )


@router.websocket(
    "/ws/users/driver/dispatches/{dispatch_id}/navigation"
)
async def driver_navigation_stream(
    websocket: WebSocket,
    dispatch_id: int,
):

    await stream_rescue(
        websocket,
        dispatch_id,
        "driver",
    )
