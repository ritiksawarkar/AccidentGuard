"""Pure display-only route instructions. Never grants dispatch or arrival permission."""
import math
from app.services.ambulance_progress import haversine


def valid_steps(segments, point_count):
    """Return bounded, ordered ORS steps, or None when guidance is unavailable."""
    if not isinstance(segments, list) or not segments or len(segments) > 32:
        return None
    out = []
    last = 0
    for segment in segments:
        if not isinstance(segment, dict) or not isinstance(segment.get("steps"), list):
            return None
        for step in segment["steps"]:
            if len(out) >= 2000 or not isinstance(step, dict):
                return None
            pair = step.get("way_points")
            kind = step.get("type")
            instruction = step.get("instruction")
            if (not isinstance(pair, list) or len(pair) != 2
                    or any(type(v) is not int for v in pair)
                    or not (last == pair[0] <= pair[1] < point_count)
                    or type(kind) is not int or not 0 <= kind <= 13
                    or not isinstance(instruction, str) or not instruction.strip()
                    or len(instruction) > 500):
                return None
            name = step.get("name")
            out.append({"type": kind, "instruction": instruction.strip(),
                        "name": name[:160] if isinstance(name, str) else "",
                        "way_points": pair[:]})
            last = pair[1]
    if not out or out[0]["way_points"][0] != 0 or last != point_count - 1:
        return None
    return out


def next_instruction(geometry, steps, travelled_m, total_m):
    """The maneuver is at the START of its step, not at its end."""
    if not isinstance(steps, list) or not steps or not math.isfinite(total_m) or total_m <= 0:
        return None
    if not math.isfinite(travelled_m) or not 0 <= travelled_m <= total_m:
        return None
    checked = valid_steps([{"steps": steps}], len(geometry))
    if checked is None:
        return None
    lengths = [0.0]
    for a, b in zip(geometry, geometry[1:]):
        lengths.append(lengths[-1] + haversine(a[1], a[0], b[1], b[0]))
    if lengths[-1] <= 0:
        return None
    # Use the same geometric-to-provider-distance scaling as calculate_progress.
    for index, step in enumerate(checked):
        if step["type"] == 11:  # Depart, not an upcoming turn.
            continue
        offset = lengths[step["way_points"][0]] / lengths[-1] * total_m
        if offset >= travelled_m - 1:
            return {"step_index": index, "type": step["type"],
                    "instruction": step["instruction"], "road_name": step["name"],
                    "distance_m": round(max(0, offset - travelled_m), 1)}
    return None
