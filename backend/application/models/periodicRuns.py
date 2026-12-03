"""When the periodic tasks last ran, how it went, and whether one is late.

The workers record every run of a periodic task (see FlaskRedisHuey.periodic_task) in one Redis hash, one JSON
document per task. Reading them back, with the schedules of the registered tasks, tells whether the scheduler runs."""

from contextlib import contextmanager
import datetime
import json
import logging
import time

import redis

import application

KEY_PERIODIC_RUNS = 'app-periodic-runs'

# A task is late once its next due minute after its last run is this far behind
LATE_AFTER_SECONDS = 5 * 60
# With tasks due every minute, nothing ran for this long: the scheduler (or every worker) is down
SCHEDULER_DOWN_AFTER_SECONDS = 10 * 60
# How far ahead to look for the next due minute of a schedule
MAX_LOOKAHEAD_MINUTES = 3 * 24 * 60
ERROR_MAX_LENGTH = 200

# What the tasks do, in the words of the App panel. Tasks missing here get their name split into words
TASK_LABELS = {
    'watchMonitoredFleets': 'Fleet watching',
    'backgroundConnectionTest': 'Connection tests',
    'backgroundFullRefresh': 'Full refreshes',
    'collectMetrics': 'Usage metrics collection',
    'runSavedQueries': 'Saved queries',
    'trimSavedQueryHistory': 'Saved query history trimming',
    'rollupMetrics': 'Usage metrics roll-up and retention',
    'purgeOldJobs': 'Job history purge',
}

logger = logging.getLogger(__name__)


def taskLabel(name):
    if name in TASK_LABELS:
        return TASK_LABELS[name]
    words = []
    for char in name:
        if char.isupper() and words:
            words.append(' ')
        words.append(char.lower() if words else char.upper())
    return ''.join(words)


def readRuns():
    """{task name: {started, finished, duration, outcome, error, last_success}}; empty when Redis cannot be read"""
    try:
        raw = application.redisClient.hgetall(KEY_PERIODIC_RUNS) or {}
    except redis.RedisError:
        return {}
    runs = {}
    for name, document in raw.items():
        try:
            runs[name] = json.loads(document)
        except (TypeError, ValueError):
            continue
    return runs


def _store(name, update):
    try:
        current = application.redisClient.hget(KEY_PERIODIC_RUNS, name)
        record = json.loads(current) if current else {}
        record.update(update)
        application.redisClient.hset(KEY_PERIODIC_RUNS, name, json.dumps(record))
    except Exception as e:
        # Recording is a side note: it never fails the task
        logger.debug(f'Could not record the run of {name}: {e}')


def errorText(error):
    """The first line of the error: database errors go on with the whole statement"""
    lines = str(error).strip().splitlines()
    text = f'{type(error).__name__}: {lines[0]}' if lines else type(error).__name__
    return text if len(text) <= ERROR_MAX_LENGTH else text[:ERROR_MAX_LENGTH - 1] + '…'


@contextmanager
def recording(name):
    """Records the start, then the end and outcome, of one run of the periodic task `name`"""
    started = time.time()
    _store(name, {'started': started})
    try:
        yield
    except Exception as e:
        finished = time.time()
        _store(name, {'finished': finished, 'duration': round(finished - started, 3), 'outcome': 'failed',
                      'error': errorText(e)})
        raise
    finished = time.time()
    _store(name, {'finished': finished, 'duration': round(finished - started, 3), 'outcome': 'ok', 'error': None,
                  'last_success': finished})


def _hueyTime(epoch, utc):
    """The naive datetime the huey scheduler compares the crontabs with"""
    if utc:
        return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).replace(tzinfo=None)
    return datetime.datetime.fromtimestamp(epoch)


def nextDue(validate, after):
    """First minute strictly after `after` (a naive datetime) at which the schedule fires, or None"""
    minute = after.replace(second=0, microsecond=0)
    for _ in range(MAX_LOOKAHEAD_MINUTES):
        minute += datetime.timedelta(minutes=1)
        if validate(minute):
            return minute
    return None


def describeSchedule(validate, utc=True):
    """"Every minute", "Every 5 minutes", "Hourly at :07", "Daily at 03:17 UTC", else "N times a day" """
    day = datetime.datetime(2026, 1, 5)
    hits = [day + datetime.timedelta(minutes=i) for i in range(24 * 60) if validate(day + datetime.timedelta(minutes=i))]
    zone = ' UTC' if utc else ''
    if len(hits) == 0:
        return 'Not every day'
    if len(hits) == 24 * 60:
        return 'Every minute'
    if len(hits) == 1:
        return f'Daily at {hits[0]:%H:%M}{zone}'
    gaps = {int((b - a).total_seconds() // 60) for a, b in zip(hits, hits[1:])}
    wraps = (24 * 60 - (hits[-1] - hits[0]).total_seconds() // 60) == min(gaps)
    if len(gaps) == 1 and wraps:
        gap = gaps.pop()
        if gap == 60:
            return f'Hourly at :{hits[0]:%M}'
        if gap < 60:
            return f'Every {gap} minutes'
        if gap % 60 == 0:
            return f'Every {gap // 60} hours'
    return f'{len(hits)} times a day'


def taskStates(huey, now=None):
    """The registered periodic tasks with their schedule and last run, in registration order:
    [{name, label, schedule, every_minute, last: {...} or None, state: ok|failed|late|never|running}]"""
    now = time.time() if now is None else now
    runs = readRuns()
    states = []
    for task in huey._registry.periodic_tasks:
        validate = task.validate_datetime
        schedule = describeSchedule(validate, huey.utc)
        run = runs.get(task.name)
        state = 'never'
        due = None
        if run and run.get('started'):
            dueMinute = nextDue(validate, _hueyTime(run['started'], huey.utc))
            if dueMinute is not None:
                if huey.utc:
                    due = dueMinute.replace(tzinfo=datetime.timezone.utc).timestamp()
                else:
                    due = dueMinute.timestamp()
            running = run.get('finished') is None or run['finished'] < run['started']
            if due is not None and now - due > LATE_AFTER_SECONDS:
                state = 'late'
            elif running:
                state = 'running'
            elif run.get('outcome') == 'failed':
                state = 'failed'
            else:
                state = 'ok'
        states.append({
            'name': task.name,
            'label': taskLabel(task.name),
            'schedule': schedule,
            'every_minute': schedule == 'Every minute',
            'last': run or None,
            'next_due': due,
            'state': state,
        })
    return states
