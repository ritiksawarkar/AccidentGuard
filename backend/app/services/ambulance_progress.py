from dataclasses import dataclass
import math

EARTH_RADIUS_M = 6371000.0

MAX_POINTS = 15000
MAX_GPS_ACCURACY = 30.0

DEVIATION_THRESHOLD_M = 50.0
BACKTRACK_TOLERANCE_M = 75.0

HEADING_TOLERANCE_DEG = 75.0
MIN_HEADING_SPEED_MPS = 3.0


@dataclass(frozen=True)
class RouteProgress:

    deviation_m: float
    travelled_m: float
    remaining_m: float
    progress_percent: float
    remaining_eta_seconds: int | None

    segment_index: int

    projected_latitude: float
    projected_longitude: float

    heading_difference: float | None

    off_route: bool
    reliable: bool
    approximate: bool = False


def finite(value):

    return (
        type(value) in (int, float)
        and math.isfinite(value)
    )


def valid_coordinate(lat, lon):

    return (
        finite(lat)
        and finite(lon)
        and -90 <= lat <= 90
        and -180 <= lon <= 180
    )


def longitude_delta(lon, reference):

    return (
        (lon - reference + 180) % 360
    ) - 180


def haversine(lat1, lon1, lat2, lon2):

    a = math.radians(lat1)
    b = math.radians(lat2)

    dlat = b - a

    dlon = math.radians(
        longitude_delta(lon2, lon1)
    )

    value = (
        math.sin(dlat / 2) ** 2
        + math.cos(a)
        * math.cos(b)
        * math.sin(dlon / 2) ** 2
    )

    return (
        2 * EARTH_RADIUS_M
        * math.asin(
            math.sqrt(
                max(0, min(1, value))
            )
        )
    )


def local_xy(lat, lon, ref_lat, ref_lon):

    x = (
        EARTH_RADIUS_M
        * math.radians(
            longitude_delta(lon, ref_lon)
        )
        * math.cos(math.radians(ref_lat))
    )

    y = (
        EARTH_RADIUS_M
        * math.radians(lat - ref_lat)
    )

    return x, y


def heading_difference(first, second):

    return abs(
        (first - second + 180) % 360 - 180
    )


def segment_heading(lat1, lon1, lat2, lon2):

    a = math.radians(lat1)
    b = math.radians(lat2)

    dlon = math.radians(
        longitude_delta(lon2, lon1)
    )

    y = math.sin(dlon) * math.cos(b)

    x = (
        math.cos(a) * math.sin(b)
        - math.sin(a)
        * math.cos(b)
        * math.cos(dlon)
    )

    return (
        math.degrees(math.atan2(y, x)) + 360
    ) % 360


def calculate_progress(
    geometry,
    latitude,
    longitude,
    accuracy_m,
    route_distance_m,
    route_duration_seconds,
    previous_travelled_m=None,
    bearing_deg=None,
    speed_mps=None,
):

    if not valid_coordinate(
        latitude, longitude
    ):
        raise ValueError("Invalid GPS coordinates")

    if (
        not finite(accuracy_m)
        or accuracy_m <= 0
    ):
        raise ValueError("Invalid GPS accuracy")

    if (
        not finite(route_distance_m)
        or route_distance_m < 0
        or not finite(route_duration_seconds)
        or route_duration_seconds < 0
    ):
        raise ValueError("Invalid route metrics")

    if (
        route_distance_m > 0
        and route_duration_seconds == 0
    ):
        raise ValueError("Invalid route duration")

    if previous_travelled_m is not None:

        if (
            not finite(previous_travelled_m)
            or not 0 <= previous_travelled_m <= route_distance_m
        ):
            raise ValueError("Invalid previous progress")

    if (
        not isinstance(geometry, list)
        or not 2 <= len(geometry) <= MAX_POINTS
    ):
        raise ValueError("Invalid route geometry")

    points = []

    for pair in geometry:

        if (
            not isinstance(pair, (list, tuple))
            or len(pair) != 2
        ):
            raise ValueError("Invalid geometry point")

        lon, lat = pair

        if not valid_coordinate(lat, lon):

            raise ValueError("Invalid geometry coordinate")

        points.append((lat, lon))

    heading_available = (
        finite(bearing_deg)
        and 0 <= bearing_deg < 360
        and finite(speed_mps)
        and speed_mps >= MIN_HEADING_SPEED_MPS
    )

    candidates = []

    cumulative = 0.0

    for index in range(len(points) - 1):

        lat1, lon1 = points[index]
        lat2, lon2 = points[index + 1]

        length = haversine(
            lat1, lon1, lat2, lon2
        )

        if length < 0.01:
            continue

        ax, ay = local_xy(
            lat1, lon1,
            latitude, longitude,
        )

        bx, by = local_xy(
            lat2, lon2,
            latitude, longitude,
        )

        dx = bx - ax
        dy = by - ay

        denominator = dx * dx + dy * dy

        if denominator <= 0:

            cumulative += length

            continue

        fraction = max(
            0,
            min(
                1,
                -(ax * dx + ay * dy)
                / denominator,
            ),
        )

        px = ax + fraction * dx
        py = ay + fraction * dy

        deviation = math.hypot(px, py)

        projected_latitude = (
            lat1 + fraction * (lat2 - lat1)
        )

        projected_longitude = (
            lon1
            + fraction
            * longitude_delta(lon2, lon1)
            + 180
        ) % 360 - 180

        difference = None

        if heading_available:

            difference = heading_difference(
                bearing_deg,
                segment_heading(
                    lat1, lon1, lat2, lon2
                ),
            )

        candidates.append({

            "index": index,

            "deviation": deviation,

            "travelled_geometry": (
                cumulative + fraction * length
            ),

            "latitude": projected_latitude,

            "longitude": projected_longitude,

            "heading_difference": difference,
        })

        cumulative += length

    if not candidates or cumulative <= 0:

        raise ValueError("Degenerate route geometry")

    for candidate in candidates:

        candidate["travelled"] = (
            candidate["travelled_geometry"]
            / cumulative
            * route_distance_m
        )

    nearest = min(
        candidates,
        key=lambda item: item["deviation"],
    )

    # Heading and prior progress should only
    # disambiguate geographically nearby segments.
    nearby = [

        item for item in candidates

        if item["deviation"]
        <= nearest["deviation"] + max(
            accuracy_m, 15.0
        )
    ]

    eligible = nearby

    progress_conflict = False

    if previous_travelled_m is not None:

        forward_candidates = [

            item for item in eligible

            if item["travelled"]
            >= previous_travelled_m
            - BACKTRACK_TOLERANCE_M
        ]

        if forward_candidates:

            eligible = forward_candidates

        else:

            progress_conflict = True

    def score(item):

        value = item["deviation"]

        difference = item["heading_difference"]

        if difference is not None:

            value += (
                difference / 180
            ) * 25

        if previous_travelled_m is not None:

            value += min(
                100,
                abs(
                    item["travelled"]
                    - previous_travelled_m
                ) * 0.02,
            )

        return value

    selected = min(eligible, key=score)

    travelled = selected["travelled"]

    remaining = max(
        0,
        route_distance_m - travelled,
    )

    progress = (
        travelled / route_distance_m * 100
        if route_distance_m > 0
        else 0
    )

    # Accuracy uncertainty must be considered.
    off_route = (
        accuracy_m <= MAX_GPS_ACCURACY
        and nearest["deviation"]
        > DEVIATION_THRESHOLD_M + accuracy_m
    )

    direction_conflict = (
        selected["heading_difference"] is not None
        and selected["heading_difference"]
        > HEADING_TOLERANCE_DEG
    )

    reliable = (
        accuracy_m <= MAX_GPS_ACCURACY
        and selected["deviation"]
        <= DEVIATION_THRESHOLD_M
        and not direction_conflict
        and not progress_conflict
    )

    # A distinct display-only mode; never make moderate fixes reliable.
    # Require a previous reliable route position and reject ambiguous nearby legs.
    ambiguity = any(
        abs(item["travelled"] - selected["travelled"]) > max(60.0, 2 * accuracy_m)
        and item["deviation"] <= selected["deviation"] + accuracy_m
        for item in nearby
    )
    approximate = (
        30.0 < accuracy_m <= 60.0
        and previous_travelled_m is not None
        and abs(travelled - previous_travelled_m) <= 120.0
        and selected["deviation"] <= 20.0
        and not direction_conflict and not progress_conflict and not ambiguity
        and route_distance_m > 0
    )

    eta = None

    if reliable and route_distance_m > 0:

        eta = round(
            route_duration_seconds
            * remaining
            / route_distance_m
        )

    return RouteProgress(

        deviation_m=round(
            nearest["deviation"], 2
        ),

        travelled_m=round(travelled, 2),

        remaining_m=round(remaining, 2),

        progress_percent=round(progress, 2),

        remaining_eta_seconds=eta,

        segment_index=selected["index"],

        projected_latitude=selected["latitude"],

        projected_longitude=selected["longitude"],

        heading_difference=(
            selected["heading_difference"]
        ),

        off_route=off_route,

        reliable=reliable,
        approximate=approximate,
    )
