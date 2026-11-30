"""The data-flow engine predicts what MISP does: each wiring of the lab, each of its events, on each instance"""

import pytest

from live_compare import dump, text
from live_wirings import WIRINGS


@pytest.mark.parametrize('wiring', WIRINGS, ids=lambda wiring: wiring.key)
def test_the_engine_predicts_where_events_land(wiring, lab, mfc, report_dir):
    run = lab.run(wiring, mfc)
    dump(run.rows, report_dir / f'{wiring.key}.json')
    report = text(run.rows)
    (report_dir / f'{wiring.key}.txt').write_text(report + '\n' + '\n'.join(run.notes) + '\n')
    print(f'\n{wiring.title}\n{report}')
    problems = [f'{row.event} on {row.instance}: {row.verdict}' for row in run.rows if row.failed] + run.problems
    assert not problems, '\n'.join(problems) + '\n\n' + report
