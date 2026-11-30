"""Fixtures of the live harness: the lab (checked before anything changes in it) and MFC's view of it"""

import json
import os
from pathlib import Path

import pytest

from live_lab import Lab
from live_predict import Mfc


@pytest.fixture(scope='session')
def lab_config():
    if not os.environ.get('MFC_LIVE_LAB'):
        pytest.skip('The live harness runs only when MFC_LIVE_LAB names its lab (see tests/live/README.md)')
    path = Path(os.environ['MFC_LIVE_LAB'])
    with open(path) as handle:
        return json.load(handle)


@pytest.fixture(scope='session')
def lab(lab_config):
    lab = Lab(lab_config)
    lab.wait_ready()
    lab.guard()
    lab.prepare()
    return lab


@pytest.fixture(scope='session')
def mfc(app, lab_config):
    from application import db
    from application.health import versions
    with pytest.MonkeyPatch.context() as patch:
        # No call to GitHub for the latest MISP release
        patch.setattr(versions, 'latest_release', lambda *args, **kwargs: None)
        yield Mfc.register(db, lab_config['instances'])


@pytest.fixture(scope='session')
def report_dir(tmp_path_factory):
    path = tmp_path_factory.mktemp('live-report')
    print(f'\nLive report: {path}')
    return path
