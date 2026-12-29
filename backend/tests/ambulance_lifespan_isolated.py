import asyncio
import ast

from pathlib import Path
from contextlib import asynccontextmanager, suppress

source = Path(
    "app/main.py"
).read_text(encoding="utf-8-sig")

tree = ast.parse(source)

functions = [
    node
    for node in tree.body
    if isinstance(node, ast.AsyncFunctionDef)
    and node.name == "lifespan"
]

assert len(functions) == 1

module = ast.Module(
    body=functions,
    type_ignores=[],
)

events = []


async def fake_worker(factory):

    events.append("WORKER_STARTED")

    try:

        await asyncio.Event().wait()

    finally:

        events.append("WORKER_STOPPED")


async def fake_scheduler_shutdown():

    events.append("ROUTING_STOPPED")


async def failed_scheduler_shutdown():

    events.append("ROUTING_SHUTDOWN_FAILED")

    raise RuntimeError("Synthetic shutdown failure")


namespace = {

    "asyncio": asyncio,

    "asynccontextmanager": asynccontextmanager,

    "suppress": suppress,

    "run": fake_worker,

    "SessionLocal": object(),

    "shutdown_routing_scheduler": (
        fake_scheduler_shutdown
    ),
}

exec(
    compile(module, "lifespan_test", "exec"),
    namespace,
)

passed = 0


def check(label, condition):

    global passed

    assert condition, label

    passed += 1

    print("PASS:", label)


async def main():

    lifespan = namespace["lifespan"]

    async with lifespan(None):

        await asyncio.sleep(0)

        check(
            "Existing emergency worker starts",
            "WORKER_STARTED" in events,
        )

        check(
            "Routing scheduler stays active during lifespan",
            "ROUTING_STOPPED" not in events,
        )

    check(
        "Routing scheduler shutdown invoked",
        "ROUTING_STOPPED" in events,
    )

    check(
        "Emergency worker cancelled cleanly",
        "WORKER_STOPPED" in events,
    )

    check(
        "Both shutdown handlers execute exactly once",
        events.count("ROUTING_STOPPED") == 1
        and events.count("WORKER_STOPPED") == 1,
    )

    events.clear()

    namespace["shutdown_routing_scheduler"] = (
        failed_scheduler_shutdown
    )

    try:

        async with lifespan(None):

            await asyncio.sleep(0)

    except RuntimeError as exc:

        check(
            "Shutdown failure is not silently hidden",
            str(exc) == "Synthetic shutdown failure",
        )

    else:

        raise AssertionError(
            "Expected synthetic shutdown failure"
        )

    check(
        "Emergency worker stops even if routing shutdown fails",
        "WORKER_STOPPED" in events,
    )


asyncio.run(main())

print("\n=== FINAL RESULT ===")
print("Total checks:", passed)
print("Failed checks: 0")
print("APPLICATION LIFESPAN TEST: PASS")
print("Database writes: 0")
print("External API requests: 0")
