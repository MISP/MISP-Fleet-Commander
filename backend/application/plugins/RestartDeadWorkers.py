import time
from typing import Dict, Optional
from application.DBModels import Server
from application.health.rules import WORKER_QUEUES, queueCounts
from application.models import mispOps
from application.models.plugins import BasePlugin, FailPluginResponse, PluginResponse, SuccessPluginResponse


# MISP answers the restart before the workers are up: they are read again until they all run, or this long
POLL_INTERVAL = 2
POLL_TIMEOUT = 20
sleep = time.sleep
clock = time.monotonic


class RestartDeadWorkers(BasePlugin):
    name = 'Restart Dead Workers'
    description = 'Restart the background workers MISP reports dead, then check that they run again'
    icon = 'fas fa-heart-pulse'
    category = 'Server state'
    quickActionName = 'Restart dead workers'
    quickActionIcon = 'heart-pulse'
    quickActionVariant = 'outline-primary'

    def action(self, server: Server, data: Optional[dict] = None) -> PluginResponse:
        return restartDeadWorkers(server)

    def quickAction(self, server: Server, data: Optional[dict] = None) -> PluginResponse:
        return restartDeadWorkers(server)


def deadByQueue(workers: dict) -> Dict[str, int]:
    """queue → its dead workers, for the queues the health rule watches"""
    dead = {}
    for name in WORKER_QUEUES:
        total, count = queueCounts(workers.get(name))
        if count:
            dead[name] = count
    return dead


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def described(dead: Dict[str, int]) -> str:
    return ', '.join(f'{name} ({count})' for name, count in dead.items())


def restartDeadWorkers(server: Server) -> PluginResponse:
    try:
        dead = deadByQueue(mispOps.workers(server))
    except mispOps.MispOpError as e:
        return FailPluginResponse({}, [e.message])
    if not dead:
        return SuccessPluginResponse({'message': 'No dead worker: nothing to restart.'})
    try:
        mispOps.restartDeadWorkers(server)
    except mispOps.MispOpError as e:
        return FailPluginResponse({}, [e.message])

    deadline = clock() + POLL_TIMEOUT
    still, readError = dead, None
    while still and clock() < deadline:
        sleep(POLL_INTERVAL)
        try:
            still, readError = deadByQueue(mispOps.workers(server)), None
        except mispOps.MispOpError as e:
            readError = e.message

    total = sum(dead.values())
    if not still and readError is None:
        return SuccessPluginResponse({'message': f'Restarted {plural(total, "dead worker")}: {", ".join(dead)}.'})
    if readError is not None:
        return FailPluginResponse({'message': f'Asked MISP to restart {plural(total, "dead worker")}.'},
                                  [f'Could not check that they run again: {readError}'])
    left = sum(still.values())
    error = f'Still dead after {POLL_TIMEOUT} s: {described(still)}'
    if left < total:
        return SuccessPluginResponse({'message': f'Restarted {total - left} of {plural(total, "dead worker")}.'},
                                     [error])
    return FailPluginResponse({'message': f'None of the {plural(total, "dead worker")} restarted.'}, [error])
