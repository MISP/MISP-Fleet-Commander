"""Smaller copies of a server's snapshot, stored beside it (`redisModel.saveServerInfo`).

A snapshot is several hundred KB, mostly MISP's settings and diagnostics, which only the server page and the baselines
read in full. Decoding every snapshot of a fleet is what made lists and health slow on large fleets, so readers that
need less read a copy:

- the **light** copy is what lists show (the fleet table, the Strategic View, the Connections page): the API user,
  usage, sync connections, the status parts of the diagnostics and the two settings they read;
- the **slim** copy is what health rules and the Strategic View's map read: every section, but of the diagnostics
  only their status parts, the state of MISP's database updates and, of each setting, its name, its value and whether
  MISP hides it.
"""

LIGHT_SNAPSHOT_SECTIONS = ('serverUser', 'serverUsage', 'connectedServers')
# The status parts of the diagnostics (and what an error answer holds)
STATUS_SERVER_SETTINGS = ('version', 'proxyStatus', 'zmqStatus', 'moduleStatus', 'workers', 'backgroundJobsStatus',
                          '_latency', '_status_code', 'error', 'message', 'name')
LIGHT_SERVER_SETTINGS = STATUS_SERVER_SETTINGS
# What the slim copy keeps of the schema diagnostic: the state of MISP's database updates, without the table, column
# and index listings that make it large
SCHEMA_STATUS_FIELDS = ('actual_db_version', 'expected_db_version', 'update_locked', 'remaining_lock_time',
                        'update_fail_number_reached', 'migrations_pending', 'migrations_pending_ids',
                        'migrations_failed', 'migrations_failed_ids', 'error')
LIGHT_FINAL_SETTINGS = ('MISP.uuid', 'MISP.background_jobs')
# What the slim copy keeps of each setting: baselines can name any setting, so every setting stays
SLIM_SETTING_FIELDS = ('setting', 'value', 'redacted')


def light(info):
    """A snapshot (`{timestamp, query_result}`, other keys kept) reduced to what lists show, flagged `light`"""
    if not isinstance(info, dict) or not isinstance(info.get('query_result'), dict):
        return info
    result = info['query_result']
    reduced = {key: result[key] for key in LIGHT_SNAPSHOT_SECTIONS if key in result}
    settings = result.get('serverSettings')
    if isinstance(settings, dict):
        reduced['serverSettings'] = {key: settings[key] for key in LIGHT_SERVER_SETTINGS if key in settings}
        if isinstance(settings.get('finalSettings'), list):
            reduced['serverSettings']['finalSettings'] = [
                entry for entry in settings['finalSettings']
                if isinstance(entry, dict) and entry.get('setting') in LIGHT_FINAL_SETTINGS]
    elif 'serverSettings' in result:
        reduced['serverSettings'] = settings
    return dict(info, query_result=reduced, light=True)


def holdsError(section) -> bool:
    """A section holding a fetch error or an HTTP error answer instead of data (see `health.engine.section_error`)"""
    if not isinstance(section, dict):
        return False
    statusCode = section.get('_status_code')
    return 'error' in section or (isinstance(statusCode, int) and statusCode >= 400)


def slim(info):
    """A snapshot (`{timestamp, query_result}`, other keys kept) whose diagnostics keep their status parts and, of each
    setting, its name, value and whether MISP hides it. Every other section stays whole. Flagged `slim`"""
    if not isinstance(info, dict) or not isinstance(info.get('query_result'), dict):
        return info
    result = dict(info['query_result'])
    settings = result.get('serverSettings')
    if isinstance(settings, dict) and not holdsError(settings):
        reduced = {key: settings[key] for key in STATUS_SERVER_SETTINGS if key in settings}
        entries = settings.get('finalSettings')
        if isinstance(entries, list):
            reduced['finalSettings'] = [
                {field: entry[field] for field in SLIM_SETTING_FIELDS if field in entry} if isinstance(entry, dict)
                else entry
                for entry in entries]
        elif 'finalSettings' in settings:
            reduced['finalSettings'] = entries
        schema = settings.get('dbSchemaDiagnostics')
        if isinstance(schema, dict):
            reduced['dbSchemaDiagnostics'] = {key: schema[key] for key in SCHEMA_STATUS_FIELDS if key in schema}
        result['serverSettings'] = reduced
    return dict(info, query_result=result, slim=True)
