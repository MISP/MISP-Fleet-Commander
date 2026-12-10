"""MISP background jobs. With background jobs on, several MISP actions only queue a job and answer its id
(`Pull queued for background execution. Job ID: 12`): `follow` waits for that job to finish and reads how it ended.

MISP has no JSON view of one job:
- `/jobs/getGenerateCorrelationProgress/{ids}` answers the status and progress of any job, despite its name. The
  status comes from the queue (Waiting, Running, Failed, Completed, or Unknown once the queue forgot the job);
- `/jobs/index/{queue}` lists every job of a queue, with its final `message` and the status MISP recorded."""

import re
import time
from dataclasses import dataclass
from typing import Dict, Iterable, Optional

from application.controllers.utils import mispGetRequest, responseJson
from application.models.mispOps import MispOpError, checked, number, records

JOB_ID = re.compile(r'Job ID:\s*(\d+)')
QUEUES = ('default', 'prio', 'cache', 'email', 'update')
# The job's status as the queue reports it, and as MISP records it in its jobs table
FINISHED = {'Completed': 'done', 'Failed': 'failed'}
RECORDED = {4: 'done', 3: 'failed'}
POLL_INTERVAL = 3
sleep = time.sleep
clock = time.monotonic


@dataclass
class JobOutcome:
    job_id: int
    # done, failed, or running when it had not finished in time
    state: str
    progress: int = 0
    # The job's final message, as MISP recorded it (`Pull completed. 3 events pulled…`)
    message: str = ''

    def text(self) -> str:
        if self.state == 'running':
            return f'MISP job {self.job_id} still running ({self.progress}%)'
        return self.message or f"MISP job {self.job_id} {'done' if self.state == 'done' else 'failed'}"


def jobIdIn(answer) -> Optional[int]:
    """The id of the job a MISP answer says it queued, from its message or the text itself"""
    if isinstance(answer, dict):
        texts = [answer.get(key) for key in ('message', 'name', 'success', 'result')]
    else:
        texts = [answer]
    for text in texts:
        found = JOB_ID.search(text) if isinstance(text, str) else None
        if found:
            return int(found.group(1))
    return None


def statuses(server, ids: Iterable[int]) -> Dict[int, dict]:
    """job id → `{status, progress}`. Jobs MISP does not know are left out"""
    ids = [int(job_id) for job_id in ids]
    result = mispGetRequest(server, f"/jobs/getGenerateCorrelationProgress/{','.join(map(str, ids))}", {},
                            rawResponse=True, nocache=True)
    if getattr(result, 'status_code', None) == 404:  # `No jobs found`
        return {}
    response = checked(result, 'Could not read the MISP job')
    data = responseJson(response)
    if not isinstance(data, dict):
        raise MispOpError('Could not read the MISP job: unexpected answer', response)
    return {
        int(key): {'status': str(value.get('job_status') or 'Unknown'), 'progress': number(value.get('progress'))}
        for key, value in data.items() if str(key).isdigit() and isinstance(value, dict)
    }


def recorded(server, queue: str, job_id: int) -> Optional[dict]:
    """The job as MISP recorded it (`message`, `status`, `progress`…), from its queue's list of jobs"""
    if queue not in QUEUES:
        raise ValueError(f'Unknown MISP queue `{queue}`')
    response = checked(mispGetRequest(server, f'/jobs/index/{queue}', {}, rawResponse=True, nocache=True),
                       'Could not read the MISP job')
    jobs = records(responseJson(response), 'Job', 'MISP jobs', response)
    return next((job for job in jobs if number(job.get('id')) == job_id), None)


def follow(server, job_id: int, queue: str, timeout: float = 300, interval: float = POLL_INTERVAL) -> JobOutcome:
    """Waits up to `timeout` seconds for the job of `queue` to finish, then reads how it ended. MispOpError when MISP
    cannot be read, or does not know the job"""
    deadline = clock() + timeout
    while True:
        status = statuses(server, [job_id]).get(job_id)
        if status is None:
            raise MispOpError(f'MISP has no job {job_id}')
        state = FINISHED.get(status['status'])
        # MISP sets the progress to 100 when a job ends, whether it worked or not
        if state is not None or status['progress'] >= 100 or clock() >= deadline:
            break
        sleep(interval)
    outcome = JobOutcome(job_id, state or 'running', status['progress'])
    job = recorded(server, queue, job_id)
    if job is not None:
        outcome.message = str(job.get('message') or '')
        # The queue may have forgotten a finished job (Unknown): MISP's own record says how it ended
        if state is None:
            outcome.state = RECORDED.get(number(job.get('status')), 'running')
    return outcome
