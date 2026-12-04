"""A real event looked up on each lab instance by the trace's unit (the `event_trace` job), compared with the copy MISP
holds there and with what the engine predicts from where it was published"""

import uuid

from live_lab import COMMENT
from live_wirings import WIRINGS


def test_the_trace_finds_each_copy_as_it_is(lab, mfc):
    from application.models import eventTrace
    wiring = next(wiring for wiring in WIRINGS if wiring.key == 'push-chain')
    lab.reset()
    state = lab.apply(wiring)
    mfc.refresh()
    events = {event.key: event for event in wiring.events}
    creator = lab.orgs[wiring.host_org('a')]['uuid'].lower()
    published = {}
    for key in ('d3', 'd2'):  # All communities: A, B and C; connected communities: A, then B as this community
        published[key] = str(uuid.uuid4())
        lab.publish(wiring, events[key], published[key], state)
    lab.settle()

    blocked = str(uuid.uuid4())
    lab.misp['c'].post('/eventBlocklists/add', {'uuids': [blocked], 'comment': COMMENT})
    try:
        for key, eventUuid in published.items():
            body = {'source': mfc.server_id('a'), 'org': creator, 'distribution': events[key].distribution, 'tags': []}
            predicted = mfc.predict(body, 'config')
            for name, server in mfc.servers.items():
                unit = eventTrace.unit(server, {'uuid': eventUuid})
                assert unit.ok, f'{key} on {name}: {unit.summary}'
                answer = unit.response
                held = lab.copy(name, eventUuid)
                assert answer['present'] == (held is not None), f'{key} on {name}'
                assert answer['site_admin'] is True
                if held is not None:
                    copy = answer['event']
                    # Made on A; pushed copies are locked on arrival
                    assert copy['locked'] == (name != 'a'), f'{key} on {name}'
                    assert (copy['distribution'], copy['published']) == (held['distribution'], held['published'])
                    assert copy['orgc']['uuid'] == creator
                    assert copy['info'].endswith(f'{wiring.key} / {key}')
                    assert unit.summary.startswith('Holds a synced copy' if name != 'a' else 'Holds the original')
                else:
                    assert answer['blocklisted'] is False, f'{key} on {name}'
                    assert unit.summary == "Doesn't hold it"
                status = predicted['nodes'][mfc.node(name)]['status']
                assert (status in ('source', 'reached')) == answer['present'], f'{key} on {name}: predicted {status}'

        unit = eventTrace.unit(mfc.servers['c'], {'uuid': blocked})
        assert unit.ok and unit.response['present'] is False
        assert unit.response['blocklisted']['comment'] == COMMENT
        assert unit.summary == "Doesn't hold it · on its event blocklist"
    finally:
        for row in lab.misp['c'].get(f'/eventBlocklists/index/event_uuid:{blocked}'):
            row = row.get('EventBlocklist', row)
            lab.misp['c'].post(f"/eventBlocklists/delete/{row['id']}")
