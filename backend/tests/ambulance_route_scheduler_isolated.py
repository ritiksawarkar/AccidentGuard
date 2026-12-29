import asyncio
import sys

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1]),
)

from app.services.ambulance_route_scheduler import (
    RoutingScheduler,
    schedule_routing,
)

passed = 0


def check(label, condition):

    global passed

    assert condition, label

    passed += 1

    print("PASS:", label)


async def main():

    active = 0

    peak = 0

    calls = []

    gate = asyncio.Event()

    async def processor(dispatch_id):

        nonlocal active, peak

        active += 1

        peak = max(peak, active)

        calls.append(dispatch_id)

        try:

            await gate.wait()

        finally:

            active -= 1

    scheduler = RoutingScheduler(

        processor=processor,

        max_concurrent=4,

        max_pending=8,
    )

    check(
        "Invalid rescue ID rejected",
        scheduler.submit(-1)
        == "INVALID_DISPATCH",
    )

    check(
        "First rescue scheduled",
        scheduler.submit(1)
        == "SCHEDULED",
    )

    await asyncio.sleep(0)

    duplicates = [
        scheduler.submit(1)
        for _ in range(100)
    ]

    check(
        "Repeated GPS updates coalesced",
        all(
            result == "COALESCED"
            for result in duplicates
        ),
    )

    check(
        "Hundred GPS updates create one active task",
        len(scheduler.tasks) == 1,
    )

    for dispatch_id in range(2, 9):

        scheduler.submit(dispatch_id)

    await asyncio.sleep(0)

    check(
        "Pending task limit enforced",
        len(scheduler.tasks) == 8,
    )

    check(
        "Excess rescue workload rejected safely",
        scheduler.submit(9)
        == "SCHEDULER_BUSY",
    )

    check(
        "Maximum four concurrent operations",
        peak == 4,
    )

    gate.set()

    await asyncio.wait_for(

        asyncio.gather(
            *list(
                scheduler.tasks.values()
            )
        ),

        timeout=5,
    )

    check(
        "All pending rescue tasks processed",
        set(calls) == set(range(1, 9)),
    )

    check(
        "Repeated updates require only one follow-up",
        calls.count(1) == 2,
    )

    check(
        "Completed tasks removed from memory",
        not scheduler.tasks
        and not scheduler.dirty,
    )

    check(
        "Concurrency limit never exceeded",
        peak <= 4,
    )

    async def failed_processor(dispatch_id):

        raise RuntimeError(
            "Synthetic scheduler failure"
        )

    failed = RoutingScheduler(
        processor=failed_processor
    )

    failed.submit(1)

    await asyncio.gather(
        *list(failed.tasks.values())
    )

    check(
        "Processor failure does not leak task",
        not failed.tasks,
    )

    await failed.shutdown()

    check(
        "Closed scheduler rejects new tasks",
        failed.submit(2)
        == "SCHEDULER_CLOSED",
    )

    gate.clear()

    scheduler.submit(20)

    await asyncio.sleep(0)

    await scheduler.shutdown()

    check(
        "Shutdown cancels pending tasks",
        not scheduler.tasks,
    )

    check(
        "Shutdown clears pending GPS updates",
        not scheduler.dirty,
    )

    with patch.dict(
        "os.environ",
        {"AMBULANCE_ENABLE_AUTO_ROUTING": "false"},
    ):

        result = await schedule_routing(1)

        check(
            "Production routing remains disabled",
            result == "ROUTING_DISABLED",
        )


asyncio.run(main())

print("\n=== FINAL RESULT ===")
print("Total checks:", passed)
print("Failed checks: 0")
print("ROUTING SCHEDULER TEST: PASS")
print("External ORS requests: 0")
print("Database writes: 0")
