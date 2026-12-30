"""Retire active routes on confirmed handover; keep historical geometry and audit."""


def retire_completed_routes(db, dispatch, timestamp):
    # Caller owns the dispatch lock and same transaction as handover.
    if dispatch.status != "COMPLETED":
        raise ValueError("Only completed rescues may retire routes here")
    from app.models import AmbulanceRoute as Route, AmbulanceRouteState as State

    states = db.query(State).filter_by(dispatch_id=dispatch.id).with_for_update().all()
    for state in states:
        state.lease_token = None
        state.lease_expires_at = None
        state.consecutive_deviations = 0
        state.last_result = "RESCUE_COMPLETED"
    routes = db.query(Route).filter_by(dispatch_id=dispatch.id, status="ACTIVE").with_for_update().all()
    for route in routes:
        route.status = "RETIRED"
        route.superseded_at = timestamp
    return len(routes)
