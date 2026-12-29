import asyncio
import logging

from app.services.ambulance_route_orchestrator import (
    process_routing,
    enabled,
)

logger = logging.getLogger(__name__)

MAX_CONCURRENT_ROUTING = 4
MAX_PENDING_RESCUES = 32


class RoutingScheduler:

    def __init__(
        self,
        processor=process_routing,
        max_concurrent=MAX_CONCURRENT_ROUTING,
        max_pending=MAX_PENDING_RESCUES,
    ):

        if max_concurrent < 1 or max_pending < 1:

            raise ValueError("Invalid scheduler limits")

        self.processor = processor

        self.max_concurrent = max_concurrent

        self.max_pending = max_pending

        self.tasks = {}

        self.dirty = set()

        self.semaphore = asyncio.Semaphore(
            max_concurrent
        )

        self.closed = False

    def submit(self, dispatch_id):

        if self.closed:

            return "SCHEDULER_CLOSED"

        if (
            type(dispatch_id) is not int
            or dispatch_id <= 0
        ):

            return "INVALID_DISPATCH"

        if dispatch_id in self.tasks:

            self.dirty.add(dispatch_id)

            return "COALESCED"

        if len(self.tasks) >= self.max_pending:

            return "SCHEDULER_BUSY"

        task = asyncio.create_task(
            self._run(dispatch_id)
        )

        self.tasks[dispatch_id] = task

        return "SCHEDULED"

    async def _run(self, dispatch_id):

        try:

            while not self.closed:

                self.dirty.discard(dispatch_id)

                async with self.semaphore:

                    await self.processor(dispatch_id)

                if dispatch_id not in self.dirty:

                    break

        except asyncio.CancelledError:

            raise

        except Exception:

            logger.warning(
                "Ambulance routing task failed"
            )

        finally:

            self.tasks.pop(
                dispatch_id,
                None,
            )

            self.dirty.discard(
                dispatch_id
            )

    async def shutdown(self):

        self.closed = True

        tasks = list(
            self.tasks.values()
        )

        for task in tasks:

            task.cancel()

        if tasks:

            await asyncio.gather(
                *tasks,
                return_exceptions=True,
            )

        self.tasks.clear()

        self.dirty.clear()


scheduler = None
scheduler_loop = None


async def schedule_routing(dispatch_id):

    global scheduler
    global scheduler_loop

    if not enabled():

        return "ROUTING_DISABLED"

    loop = asyncio.get_running_loop()

    if (
        scheduler is None
        or scheduler_loop is not loop
    ):

        scheduler = RoutingScheduler()

        scheduler_loop = loop

    return scheduler.submit(dispatch_id)


async def shutdown_routing_scheduler():

    global scheduler
    global scheduler_loop

    if scheduler is not None:

        await scheduler.shutdown()

    scheduler = None

    scheduler_loop = None
