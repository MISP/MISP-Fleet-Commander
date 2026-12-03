"""Maintenance of Fleet Commander's own database, run from the App settings panel: one action at a time.

Each action returns {ok, message, details, output}: ok is False when it ran and found something wrong. A refusal or
a failure raises MaintenanceError with the reason."""

from contextlib import contextmanager
import datetime
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

import redis

import application
from application.models import appHealth

LOCK_KEY = 'app-maintenance-lock'
LOCK_SECONDS = 30 * 60
SCHEMA_UPDATE_TIMEOUT = 15 * 60
BUSY_TIMEOUT = 30
INTEGRITY_MAX_ERRORS = 20
OUTPUT_MAX_LINES = 60

ACTION_LABELS = {
    'update_schema': 'Updating the database schema',
    'backup': 'Backing up the database',
    'compact': 'Compacting the database',
    'integrity_check': 'Checking the database for damage',
}

# When Redis is down, the actions are still one at a time within this process
_processLock = threading.Lock()


class MaintenanceError(Exception):
    def __init__(self, message, status=400, details=None, output=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.details = details or []
        self.output = output


@contextmanager
def exclusive(action):
    """Only one maintenance action runs at a time, across the web server's processes"""
    token = f'{action}:{uuid.uuid4().hex}'
    redisLocked = False
    try:
        if not application.redisClient.set(LOCK_KEY, token, nx=True, ex=LOCK_SECONDS):
            running = (application.redisClient.get(LOCK_KEY) or '').split(':', 1)[0]
            raise MaintenanceError(f'{ACTION_LABELS.get(running, "Another maintenance action")} is in progress: '
                                   'wait for it to finish', status=409)
        redisLocked = True
    except redis.RedisError:
        pass
    if not _processLock.acquire(blocking=False):
        if redisLocked:
            releaseLock(token)
        raise MaintenanceError('Another maintenance action is in progress: wait for it to finish', status=409)
    try:
        yield
    finally:
        _processLock.release()
        if redisLocked:
            releaseLock(token)


def releaseLock(token):
    try:
        if application.redisClient.get(LOCK_KEY) == token:
            application.redisClient.delete(LOCK_KEY)
    except redis.RedisError:
        pass


def result(message, details=None, output=None, ok=True):
    return {'ok': ok, 'message': message, 'details': details or [], 'output': output}


def requireSpace(path, extra=0):
    """Refuses when the disk cannot hold one more copy of the database"""
    size = path.stat().st_size + extra
    needed = int(size * 1.1)
    free = appHealth.diskFree(path)
    if free is not None and free < needed:
        raise MaintenanceError(f'Not enough free disk space: {appHealth.formatBytes(needed)} is needed, '
                               f'{appHealth.formatBytes(free)} is free')


def formatElapsed(seconds):
    if seconds < 1:
        return f'{max(seconds * 1000, 1):.0f} ms'
    if seconds < 120:
        return f'{seconds:.1f} seconds'
    return f'{seconds / 60:.0f} minutes'


def walSize(path):
    walPath = f'{path}-wal'
    return os.path.getsize(walPath) if os.path.exists(walPath) else 0


# Backup ----------------------------------------------------------------------------------------------------------

def createBackup(suffix=''):
    """Copies the database, consistently even while it is written to, into the backup folder. Returns
    {name, path, size}"""
    path = appHealth.databasePath()
    if not path.exists():
        raise MaintenanceError('The database file does not exist')
    requireSpace(path, walSize(path))
    directory = appHealth.backupDirectory()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    target = directory / f'{path.stem}-{stamp}{suffix}.db'
    counter = 1
    while target.exists():
        counter += 1
        target = directory / f'{path.stem}-{stamp}{suffix}-{counter}.db'
    try:
        source = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=BUSY_TIMEOUT)
        try:
            copy = sqlite3.connect(target)
            try:
                source.backup(copy)
            finally:
                copy.close()
        finally:
            source.close()
    except sqlite3.Error as e:
        try:
            target.unlink()
        except OSError:
            pass
        raise MaintenanceError(f'The database could not be copied: {e}', status=500)
    os.chmod(target, 0o600)
    return {'name': target.name, 'path': str(target), 'size': target.stat().st_size}


def backup():
    with exclusive('backup'):
        copy = createBackup()
    return result(f'Saved {copy["name"]} ({appHealth.formatBytes(copy["size"])})',
                  [f'In {appHealth.backupDirectory()}. It holds the encrypted MISP authkeys: keep the encryption '
                   'key apart from it.'])


# Schema update ---------------------------------------------------------------------------------------------------

def runMigrations():
    """`flask db upgrade` in its own process: the command the documentation gives, and alembic's logging setup
    stays out of the web server. Returns (return code, output)"""
    env = dict(os.environ, FLASK_APP='wsgi.py')
    completed = subprocess.run([sys.executable, '-m', 'flask', 'db', 'upgrade'], cwd=appHealth.BACKEND_DIR, env=env,
                               capture_output=True, text=True, timeout=SCHEMA_UPDATE_TIMEOUT)
    return completed.returncode, (completed.stdout or '') + (completed.stderr or '')


UPGRADE_LINE = re.compile(r'Running upgrade (?P<from>[^\s,]*) -> (?P<to>[^\s,]+)(?:, (?P<message>.*))?')


def appliedUpdates(output):
    applied = []
    for match in UPGRADE_LINE.finditer(output):
        message = (match['message'] or '').strip()
        applied.append(f'{message if message and message != "empty message" else "Revision"} ({match["to"]})')
    return applied


def tail(output):
    lines = output.strip().splitlines()
    return '\n'.join(lines[-OUTPUT_MAX_LINES:])


def updateSchema():
    with exclusive('update_schema'):
        schema = appHealth.schemaState()
        if schema['state'] not in ('pending', 'empty'):
            raise MaintenanceError({
                'current': 'The schema is already up to date',
                'ahead': 'The database is newer than this code: it cannot be updated',
                'multiple-heads': 'The migrations of this code have several heads: they need a merge first',
            }.get(schema['state'], 'The schema cannot be updated'))
        copy = createBackup('-before-update')
        try:
            code, output = runMigrations()
        except subprocess.TimeoutExpired:
            raise MaintenanceError(f'The update did not finish within {SCHEMA_UPDATE_TIMEOUT // 60} minutes',
                                   status=500, details=[f'Backup taken before: {copy["name"]}'])
        applied = appliedUpdates(output)
        if code != 0:
            raise MaintenanceError('The update failed', status=500,
                                   details=applied + [f'Backup taken before: {copy["name"]}'], output=tail(output))
    count = len(applied)
    return result(f'Applied {appHealth.plural(count, "update")}' if count else 'The schema is up to date',
                  applied + [f'Backup taken before: {copy["name"]}'], tail(output))


# Compact ---------------------------------------------------------------------------------------------------------

def compact():
    with exclusive('compact'):
        path = appHealth.databasePath()
        requireSpace(path, walSize(path))
        before = path.stat().st_size + walSize(path)
        started = time.monotonic()
        try:
            connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT, isolation_level=None)
            try:
                connection.execute('VACUUM')
                if connection.execute('PRAGMA journal_mode').fetchone()[0] == 'wal':
                    connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            finally:
                connection.close()
        except sqlite3.OperationalError as e:
            if 'locked' in str(e) or 'busy' in str(e):
                raise MaintenanceError('The database stayed busy: try again in a moment', status=409)
            raise MaintenanceError(f'The database could not be compacted: {e}', status=500)
        after = path.stat().st_size + walSize(path)
    return result(f'Reclaimed {appHealth.formatBytes(max(before - after, 0))}',
                  [f'{appHealth.formatBytes(before)} before, {appHealth.formatBytes(after)} now, in '
                   f'{formatElapsed(time.monotonic() - started)}'])


# Integrity -------------------------------------------------------------------------------------------------------

def integrityCheck():
    with exclusive('integrity_check'):
        path = appHealth.databasePath()
        started = time.monotonic()
        try:
            connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=BUSY_TIMEOUT)
            try:
                rows = connection.execute(f'PRAGMA integrity_check({INTEGRITY_MAX_ERRORS})').fetchall()
            finally:
                connection.close()
        except sqlite3.Error as e:
            raise MaintenanceError(f'The database could not be checked: {e}', status=500)
    elapsed = f'Checked in {formatElapsed(time.monotonic() - started)}'
    problems = [row[0] for row in rows if row and row[0] != 'ok']
    if problems:
        return result(f'{appHealth.plural(len(problems), "problem")} found'
                      + (f' (the first {INTEGRITY_MAX_ERRORS})' if len(problems) >= INTEGRITY_MAX_ERRORS else ''),
                      [elapsed, 'Restore a backup taken before the damage, or ask for help with the output below.'],
                      '\n'.join(problems), ok=False)
    return result('No damage found', [elapsed])


ACTIONS = {
    'update_schema': updateSchema,
    'backup': backup,
    'compact': compact,
    'integrity_check': integrityCheck,
}


def run(action):
    if action not in ACTIONS:
        raise MaintenanceError(f'Unknown action {action}', status=404)
    return ACTIONS[action]()
