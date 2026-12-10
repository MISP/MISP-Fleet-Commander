import json
from typing import List, Optional, Union
from urllib.parse import quote
from application.DBModels import Server
from application.controllers.utils import mispGetRequest, mispPostRequest, mispRequestError
from application.models.plugins import BasePlugin, ErrorPluginResponse, PluginResponse, SuccessPluginResponse, FailPluginResponse, toggleOutcome

# The filter that targets every sync connection: an empty one is refused, so that none is changed by accident
ALL_CONNECTIONS = '*'
# What a connection had in `push_rules` when MISP stores none; older MISP versions refuse an edit without it
NO_PUSH_RULES = '{"tags": []}'


class ModifySyncConnection(BasePlugin):
    name = 'Modify Sync Connection'
    description = 'Modifies the synchronisation configuration of the sync connections matching a filter.'
    icon = 'fas fa-network-wired'
    category = 'Synchronisation'
    action_parameters = [
        PluginResponse.genActionParameter('url_index_filters', 'text', 'Sync connections', 'Part of the name or URL of the sync connections to change (case-insensitive), or `*` for all of them', 'misp.example.org'),
        PluginResponse.genActionParameter('payload', 'textarea', 'Synchronisation JSON', 'The fields to change; the others are left as they are', '{"push": 1}'),
    ]

    def action(self, server: Server, data: Optional[dict] = {}) -> Union[PluginResponse, List[PluginResponse]]:
        urlFilter = str(data.get('url_index_filters') or '').strip()
        if not urlFilter:
            return ErrorPluginResponse({}, [f'Give part of the name or URL of the sync connections to change, or `{ALL_CONNECTIONS}` for all of them'])
        try:
            payload = json.loads(data.get('payload') or '')
        except Exception as e:
            return ErrorPluginResponse({}, [f'Invalid JSON: {e}'])
        if not isinstance(payload, dict) or not payload:
            return ErrorPluginResponse({}, ['The JSON must be an object holding the fields to change, such as {"push": 1}'])
        syncConnections = ModifySyncConnection.getFilteredServers(server, urlFilter)
        if isinstance(syncConnections, dict):
            return FailPluginResponse({}, [str(syncConnections.get('error', syncConnections))])
        if not syncConnections:
            return SuccessPluginResponse({'message': f'No sync connection matches `{urlFilter}`: nothing changed.', 'data': {'successes': [], 'errors': []}})
        return ModifySyncConnection.pushChangesToAllServers(server, syncConnections, payload)

    @classmethod
    def payloadFor(cls, syncConnection: dict, payload: dict) -> dict:
        """The changes for one connection. `push_rules` left out would be required by older MISP versions, and the
        filler they used to get (no rules) wiped the connection's push filters: its own rules are sent back instead"""
        changes = dict(payload)
        if 'push_rules' not in changes:
            current = syncConnection['Server'].get('push_rules')
            changes['push_rules'] = current if isinstance(current, str) and current.strip() else NO_PUSH_RULES
        return changes

    @classmethod
    def getFilteredServers(cls, server: Server, urlFilter: str) -> Union[list, dict]:
        # Never from the cache: each connection's own `push_rules` are sent back, they must be the current ones
        if urlFilter == ALL_CONNECTIONS:
            return mispGetRequest(server, '/servers/index', nocache=True)
        servers = mispGetRequest(server, f"/servers/index/search:{quote(urlFilter, safe='')}", nocache=True)
        if isinstance(servers, dict):
            return servers

        # Filtered here too: MISP before 2.4.171 does not filter its server index
        wanted = urlFilter.lower()
        return [syncConnection for syncConnection in servers
                if wanted in str(syncConnection['Server'].get('name') or '').lower()
                or wanted in str(syncConnection['Server'].get('url') or '').lower()]

    @classmethod
    def pushChangesToAllServers(cls, server: Server, syncConnections: list, payload: dict) -> PluginResponse:
        successes, errors = [], []
        for syncConnection in syncConnections:
            label = syncConnection['Server'].get('name') or syncConnection['Server'].get('url') or syncConnection['Server']['id']
            result = ModifySyncConnection.pushChanges(server, syncConnection['Server']['id'], cls.payloadFor(syncConnection, payload))
            if result['success']:
                successes.append(label)
            else:
                errors.append(f"{label} - {result['error']}")
        return toggleOutcome('changed', 'sync connections', successes, errors)

    @classmethod
    def pushChanges(cls, server: Server, serverID: int, payload: dict) -> dict:
        """Unreachable, an HTTP error and a refusal answered with HTTP 200 (`saved: false`) all fail"""
        result = mispPostRequest(server, f"/servers/edit/{serverID}", data=payload, rawResponse=True, nocache=True)
        error = mispRequestError(result)
        return {'success': error is None, 'error': error}
