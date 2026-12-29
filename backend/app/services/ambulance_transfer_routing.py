"""Driver-only transfer leg. The original dispatch owns the lease until custody changes."""
from types import SimpleNamespace

from anyio import from_thread

from app.models import AmbulanceRoute as Route, AmbulanceRouteState as State
from app.models.ambulance import utc_now
from app.services.ambulance_routing import RouteRequest, calculate_route
from app.services.ambulance_reroute import evaluate_sample, RerouteState
from app.services.ambulance_route_coordination import (
    acquire_locked_lease, read_decision_state, write_decision_state,
)
from app.services.ambulance_route_tracking import unavailable, utc_string
from app.services.ambulance_route_orchestrator import enabled
from app.services.road_routing import Point

LEG = "TO_TRANSFER"


def route_state(db, dispatch_id):
    # Caller has locked the original dispatch and both reservations.
    state = db.query(State).filter_by(dispatch_id=dispatch_id, leg=LEG).populate_existing().with_for_update().first()
    if state is None:
        state = State(dispatch_id=dispatch_id, leg=LEG)
        db.add(state)
        db.flush()
    return state


def read_route(db, dispatch_id):
    return db.query(Route).filter_by(dispatch_id=dispatch_id, leg=LEG).order_by(
        Route.version.desc()).populate_existing().with_for_update().first()


def sample(route, latest, state, now):
    # Transfer GPS is authenticated against the temporary hold and has no normal
    # dispatch ID. Adapt a copy for the common deviation policy, never the ORM row.
    fix = SimpleNamespace(**{key: getattr(latest, key) for key in (
        "latitude", "longitude", "captured_at", "received_at", "speed_mps", "bearing_deg",
        "accuracy_m", "tracking_session_id", "sequence_number", "is_mock")})
    fix.dispatch_id = route.dispatch_id
    decision = evaluate_sample(route, fix, read_decision_state(state), now)
    if decision.reason == "DUPLICATE_OR_OLD_SAMPLE" and latest.sequence_number == state.last_sequence:
        # Replay progress without counting a polling repeat as another GPS deviation.
        replay = RerouteState(previous_travelled_m=state.previous_travelled_m)
        return evaluate_sample(route, fix, replay, now)
    write_decision_state(state, decision.state)
    return decision


def navigation(route, decision):
    progress = decision.progress
    if progress is None or progress.off_route or not progress.reliable:
        return unavailable(decision.reason, LEG)
    return {
        "route_available": True, "navigation_leg": LEG, "route_status": "AVAILABLE",
        "remaining_distance_m": progress.remaining_m, "eta_seconds": progress.remaining_eta_seconds,
        "route": {
            "id": route.id, "version": route.version, "provider": route.provider,
            "leg": LEG, "geometry": {"type": "LineString", "coordinates": route.geometry},
            "destination": {"latitude": route.destination_latitude, "longitude": route.destination_longitude},
            "distance_m": route.distance_m, "duration_seconds": route.duration_seconds,
            "expires_at": utc_string(route.expires_at), "live_traffic": False,
        },
    }


def transfer_route(db, transfer, latest, revalidate):
    """Called from a synchronous FastAPI handler. Commit the lease before ORS I/O."""
    if not enabled():
        return unavailable("ROUTING_DISABLED", LEG)
    now = utc_now()
    dispatch_id = transfer.original_dispatch_id
    tid = transfer.id
    request = RouteRequest(dispatch_id, LEG, Point(latest.latitude, latest.longitude),
                           Point(transfer.transfer_latitude, transfer.transfer_longitude),
                           latest.sequence_number, latest.tracking_session_id,
                           transfer.revision, transfer.hospital_id)
    state = route_state(db, dispatch_id)
    route = read_route(db, dispatch_id)
    matching = (route is not None and route.status == "ACTIVE" and route.expires_at
                and route.expires_at > now and route.provider == "ORS"
                and (route.provider_metadata or {}).get("transfer_id") == tid
                and route.origin_tracking_session_id == request.tracking_session_id
                and route.destination_latitude == request.destination.latitude
                and route.destination_longitude == request.destination.longitude)
    if matching:
        decision = sample(route, latest, state, now)
        if not decision.should_reroute:
            return navigation(route, decision)
    lease = acquire_locked_lease(state, now)
    if not lease.acquired:
        return unavailable(lease.reason, LEG)
    previous = route.id if route else None
    db.commit()
    # Run the shared async router on its owning ASGI loop with no DB locks.
    try:
        values = from_thread.run(calculate_route, request, None, bool(matching))
    except Exception:
        values = None

    transfer, latest = revalidate()
    state = route_state(db, dispatch_id)
    route = read_route(db, dispatch_id)
    now = utc_now()
    if (state.lease_token != lease.token or not state.lease_expires_at or state.lease_expires_at <= now
            or (route.id if route else None) != previous):
        return unavailable("ROUTE_SUPERSEDED", LEG)
    state.lease_token = state.lease_expires_at = None
    if (transfer.id != tid or transfer.status != "EN_ROUTE" or transfer.revision != request.dispatch_revision
            or latest.tracking_session_id != request.tracking_session_id
            or latest.sequence_number < request.gps_sequence
            or request.destination != Point(transfer.transfer_latitude, transfer.transfer_longitude)):
        state.last_result = "CONTEXT_CHANGED"
        return unavailable(state.last_result, LEG)
    if not values or values["expires_at"] <= now:
        state.last_result = "ROUTING_UNAVAILABLE"
        return unavailable(state.last_result, LEG)
    values["provider_metadata"]["transfer_id"] = tid
    candidate = Route(**values, status="ACTIVE", version=route.version + 1 if route else 1,
                      previous_route_id=previous, reroute_reason="DEVIATION" if matching else "TRANSFER")
    if route:
        route.status, route.superseded_at = "SUPERSEDED", now
    db.add(candidate)
    db.flush()
    state.last_result = "SAVED"
    return navigation(candidate, sample(candidate, latest, state, now))
