from dataclasses import dataclass
from functools import partial
import asyncio
import logging
import os

from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal

from app.models import (
    Accident,
    Hospital,
    User,
    Ambulance,
    AmbulanceDispatch as Dispatch,
    AmbulanceLatestLocation as Latest,
    AmbulanceDriverAssignment as Assignment,
    HospitalDriverMembership as Membership,
    AmbulanceRoute as Route,
)

from app.models.ambulance import utc_now

from app.routers.ambulance_drivers import hospital_approved

from app.services.road_routing import Unavailable

from app.services.ambulance_routing import (
    RouteRequest,
    build_route_request,
    calculate_route,
)

from app.services.ambulance_route_store import (
    persist_route,
    locked,
)

from app.services.ambulance_route_coordination import (
    lock_state,
    read_decision_state,
    write_decision_state,
    acquire_locked_lease,
    finish_route_lease,
)

from app.services.ambulance_reroute import (
    evaluate_sample,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RoutingWork:

    request: RouteRequest

    expected_route_id: int | None

    reason: str

    lease_token: str


def enabled():

    return (
        os.getenv(
            "AMBULANCE_ENABLE_AUTO_ROUTING",
            "false",
        ).lower() == "true"
    )


def prepare_work(
    dispatch_id,
    factory=SessionLocal,
    now=None,
):

    with factory() as db:

        with db.begin():

            initial = db.get(
                Dispatch,
                dispatch_id,
            )

            if initial is None:

                return "RESCUE_UNAVAILABLE", None

            accident_id = initial.accident_id
            hospital_id = initial.hospital_id

            locked(db, Accident, accident_id)

            hospital = locked(
                db, Hospital, hospital_id
            )

            if (
                hospital is None
                or not hospital.is_active
                or not hospital_approved(hospital.id)
            ):

                return "HOSPITAL_UNAVAILABLE", None

            dispatch = locked(
                db, Dispatch, dispatch_id
            )

            if (
                dispatch is None
                or dispatch.hospital_id != hospital_id
                or dispatch.accident_id != accident_id
            ):

                return "RESCUE_CHANGED", None

            if dispatch.status in (
                "ASSIGNED",
                "EN_ROUTE_TO_VICTIM",
            ):

                leg = "TO_VICTIM"

            elif dispatch.status in (
                "PATIENT_PICKED_UP",
                "EN_ROUTE_TO_HOSPITAL",
            ):

                leg = "TO_HOSPITAL"

            else:

                return "NAVIGATION_NOT_REQUIRED", None

            row = lock_state(
                db,
                dispatch_id,
                leg,
                create=True,
            )

            if row is None:

                return "RESCUE_UNAVAILABLE", None

            ambulance = locked(
                db,
                Ambulance,
                dispatch.ambulance_id,
            )

            driver = locked(
                db,
                User,
                dispatch.driver_user_id,
            )

            if (
                ambulance is None
                or not ambulance.is_active
                or ambulance.fleet_status != "OPERATIONAL"
                or ambulance.hospital_id != hospital_id
                or driver is None
                or not driver.is_active
            ):

                return "DRIVER_UNAVAILABLE", None

            assignment = locked(
                db,
                Assignment,
                ambulance.id,
            )

            membership = db.query(
                Membership
            ).filter_by(
                hospital_id=hospital_id,
                user_id=driver.id,
            ).populate_existing().with_for_update().first()

            if (
                assignment is None
                or assignment.hospital_id != hospital_id
                or assignment.driver_user_id != driver.id
                or membership is None
                or membership.status != "ACCEPTED"
                or membership.duty_status != "ON_DUTY"
            ):

                return "ASSIGNMENT_UNAVAILABLE", None

            latest = locked(
                db,
                Latest,
                ambulance.id,
            )

            if latest is None:

                return "GPS_UNAVAILABLE", None

            generation = max(
                assignment.assigned_at,
                membership.updated_at,
                dispatch.assigned_at,
            ).replace(microsecond=0)

            if (
                latest.assignment_started_at
                != assignment.assigned_at
                or latest.captured_at < generation
                or latest.received_at < generation
            ):

                return "GPS_ASSIGNMENT_CHANGED", None

            receiving = locked(
                db,
                Hospital,
                dispatch.receiving_hospital_id,
            )

            timestamp = now or utc_now()

            try:

                request = build_route_request(
                    dispatch,
                    latest,
                    receiving,
                    timestamp,
                )

            except Unavailable as exc:

                row.consecutive_deviations = 0

                row.last_result = str(exc).upper()

                return row.last_result, None

            if (
                row.lease_token
                and row.lease_expires_at
                and row.lease_expires_at > timestamp
            ):

                return "REQUEST_IN_PROGRESS", None

            routes = db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                leg=leg,
                status="ACTIVE",
            ).with_for_update().all()

            if len(routes) > 1:

                return "MULTIPLE_ACTIVE_ROUTES", None

            route = routes[0] if routes else None

            reason = None

            if route is None:

                reason = "INITIAL_ROUTE"

            elif (
                route.destination_latitude
                != request.destination.latitude
                or route.destination_longitude
                != request.destination.longitude
            ):

                reason = "DESTINATION_CHANGED"

            elif (
                route.expires_at is None
                or route.expires_at <= timestamp
            ):

                reason = "ROUTE_EXPIRED"

            elif (
                route.origin_tracking_session_id
                != request.tracking_session_id
            ):

                reason = "SESSION_CHANGED"

            else:

                decision = evaluate_sample(
                    route,
                    latest,
                    read_decision_state(row),
                    timestamp,
                )

                write_decision_state(
                    row,
                    decision.state,
                )

                row.last_result = decision.reason

                if not decision.should_reroute:

                    return decision.reason, None

                reason = "OFF_ROUTE"

            lease = acquire_locked_lease(
                row,
                timestamp,
            )

            if not lease.acquired:

                return lease.reason, None

            return "ROUTING_REQUIRED", RoutingWork(

                request=request,

                expected_route_id=(
                    route.id if route else None
                ),

                reason=reason,

                lease_token=lease.token,
            )


def commit_work(
    work,
    values,
    factory,
    now=None,
):

    with factory() as db:

        return persist_route(

            db,

            work.request,

            values,

            work.expected_route_id,

            work.reason,

            now=now,

            lease_token=work.lease_token,
        )


def release_work(
    work,
    outcome,
    factory,
):

    with factory() as db:

        return finish_route_lease(

            db,

            work.request.dispatch_id,

            work.request.leg,

            work.lease_token,

            outcome[:80],
        )


async def process_routing(
    dispatch_id,
    *,
    factory=SessionLocal,
    provider=None,
    clock=utc_now,
):

    if not enabled():

        return {
            "status": "ROUTING_DISABLED"
        }

    try:

        status, work = await run_in_threadpool(

            partial(
                prepare_work,
                dispatch_id,
                factory,
                clock(),
            )
        )

    except SQLAlchemyError:

        logger.warning(
            "Ambulance route preparation failed"
        )

        return {
            "status": "DATABASE_UNAVAILABLE"
        }

    if work is None:

        return {
            "status": status
        }

    outcome = "PROVIDER_FAILED"

    try:

        # No database transaction is held
        # while contacting the routing provider.

        values = await asyncio.wait_for(

            calculate_route(
                work.request,
                provider=provider,
                refresh=(
                    work.reason != "INITIAL_ROUTE"
                ),
            ),

            timeout=10,
        )

        saved = await run_in_threadpool(

            partial(
                commit_work,
                work,
                values,
                factory,
                clock(),
            )
        )

        outcome = "ROUTE_SAVED"

        return {

            "status": "ROUTE_SAVED",

            **saved,
        }

    except Unavailable as exc:

        outcome = str(exc).upper()

        return {
            "status": outcome
        }

    except asyncio.TimeoutError:

        outcome = "PROVIDER_TIMEOUT"

        return {
            "status": outcome
        }

    except SQLAlchemyError:

        outcome = "DATABASE_UNAVAILABLE"

        return {
            "status": outcome
        }

    except asyncio.CancelledError:

        outcome = "REQUEST_CANCELLED"

        raise

    finally:

        if outcome != "ROUTE_SAVED":

            try:

                await run_in_threadpool(

                    release_work,

                    work,

                    outcome,

                    factory,
                )

            except SQLAlchemyError:

                # The lease can recover after expiry.

                logger.warning(
                    "Ambulance route lease release failed"
                )
