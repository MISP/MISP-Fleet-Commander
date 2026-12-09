"""Following a job MISP queued: its id from MISP's answer, its status while it runs, how it ended"""

import pytest

from test_plugin_failures import UNREACHABLE, Answer, Server, stub


@pytest.fixture(autouse=True)
def _app(app):
    return app


@pytest.mark.parametrize("answer, expected", [
    ({"message": "Server updateJSON job queued. Job ID: 160"}, 160),
    ({"saved": True, "success": True, "name": "Pull queued for background execution. Job ID: 12",
      "message": "Pull queued for background execution. Job ID: 12"}, 12),
    ("Top correlation list generation queued for background processing. Job ID: 7.", 7),
    ({"result": "Pull queued for background execution."}, None),  # Feed fetches give no id
    ({"message": "Pull completed. 3 events pulled, 0 events could not be pulled."}, None),
    (None, None),
])
def test_job_id_in_misp_answers(answer, expected):
    from application.models.mispJobs import jobIdIn
    assert jobIdIn(answer) == expected


def progress(**jobs):
    """`/jobs/getGenerateCorrelationProgress`: job id → (status, progress)"""
    return Answer(200, {str(job_id[1:]): {"job_status": status, "progress": done} for job_id, (status, done) in jobs.items()})


NO_JOB = Answer(404, {"name": "No jobs found", "message": "No jobs found", "url": "/jobs/getGenerateCorrelationProgress/9"},
                "Not Found")


def index(*jobs):
    """`/jobs/index/default`: (id, status, message)"""
    return Answer(200, [{"Job": {"id": str(job_id), "job_type": "updateJSON", "status": str(status), "progress": "100",
                                 "message": message, "worker": "default"}, "Org": {}}
                        for job_id, status, message in jobs])


class FakeMisp:
    """Answers the job's progress as listed in `readings`, one per read (the last one stays), and the queue's jobs"""
    def __init__(self, *readings, jobs=None):
        self.readings, self.jobs, self.urls = list(readings), jobs or index(), []

    def get(self, server, url, *rest):
        self.urls.append(url)
        if url.startswith("/jobs/index/"):
            return self.jobs
        assert url.startswith("/jobs/getGenerateCorrelationProgress/")
        return self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]


@pytest.fixture()
def jobs(monkeypatch):
    from application.models import mispJobs
    now = [0.0]
    monkeypatch.setattr(mispJobs, "clock", lambda: now[0])
    monkeypatch.setattr(mispJobs, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))

    def use(misp):
        stub(monkeypatch, mispJobs, get=misp.get)
        return mispJobs
    return use


def test_statuses_of_any_job(jobs):
    misp = FakeMisp(progress(j160=("Running", 40), j12=("Completed", 100)))
    assert jobs(misp).statuses(Server(), [160, 12, 99]) == {160: {"status": "Running", "progress": 40},
                                                            12: {"status": "Completed", "progress": 100}}
    assert misp.urls == ["/jobs/getGenerateCorrelationProgress/160,12,99"]
    assert jobs(FakeMisp(NO_JOB)).statuses(Server(), [9]) == {}


def test_a_job_is_followed_until_it_ends(jobs):
    misp = FakeMisp(progress(j160=("Waiting", 0)), progress(j160=("Running", 40)), progress(j160=("Completed", 100)),
                    jobs=index((161, 2, "Running"), (160, 4, "All JSON structures updated")))
    outcome = jobs(misp).follow(Server(), 160, "default", timeout=60, interval=2)
    assert (outcome.state, outcome.progress, outcome.message) == ("done", 100, "All JSON structures updated")
    assert outcome.text() == "All JSON structures updated"
    assert misp.urls[-1] == "/jobs/index/default" and len(misp.urls) == 4


def test_a_failed_job_says_why(jobs):
    misp = FakeMisp(progress(j12=("Failed", 100)), jobs=index((12, 3, "ERROR: Remote server unreachable")))
    outcome = jobs(misp).follow(Server(), 12, "default")
    assert (outcome.state, outcome.text()) == ("failed", "ERROR: Remote server unreachable")


def test_a_job_the_queue_forgot_ends_as_misp_recorded_it(jobs):
    misp = FakeMisp(progress(j12=("Unknown", 100)), jobs=index((12, 3, "Job failed.")))
    outcome = jobs(misp).follow(Server(), 12, "default")
    assert (outcome.state, outcome.message) == ("failed", "Job failed.")
    assert len(misp.urls) == 2  # No wait: the progress says it ended

    misp = FakeMisp(progress(j12=("Unknown", 100)), jobs=index())
    outcome = jobs(misp).follow(Server(), 12, "default")
    assert (outcome.state, outcome.text()) == ("running", "MISP job 12 still running (100%)")


def test_a_job_still_running_after_the_timeout(jobs):
    misp = FakeMisp(progress(j12=("Running", 30)), jobs=index((12, 2, "Pulling events")))
    outcome = jobs(misp).follow(Server(), 12, "default", timeout=10, interval=3)
    assert (outcome.state, outcome.progress) == ("running", 30)
    assert outcome.text() == "MISP job 12 still running (30%)"
    assert len(misp.urls) == 6  # Read at 0, 3, 6, 9, 12 s, then the queue


def test_failures_to_read_the_job(jobs):
    from application.models.mispOps import MispOpError
    with pytest.raises(MispOpError, match="MISP has no job 9"):
        jobs(FakeMisp(NO_JOB)).follow(Server(), 9, "default")
    with pytest.raises(MispOpError, match="Could not read the MISP job: Server unreachable"):
        jobs(FakeMisp(UNREACHABLE)).follow(Server(), 9, "default")
    with pytest.raises(MispOpError, match="Could not list the MISP jobs: unexpected answer"):
        jobs(FakeMisp(progress(j9=("Completed", 100)), jobs=Answer(200, {"oops": 1}))).follow(Server(), 9, "default")
    with pytest.raises(ValueError):
        jobs(FakeMisp(progress(j9=("Completed", 100)))).follow(Server(), 9, "nope")
