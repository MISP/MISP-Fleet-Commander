from typing import List, Optional
from application.DBModels import Server
from application.models import mispOps, pluginLists
from application.models.plugins import BasePlugin, ErrorPluginResponse, FailPluginResponse, PluginResponse, toggleOutcome, PreviewError, selectedOnly


STATUS = PluginResponse.genActionParameter('enabled', 'select', 'Status', 'Attributes matching an enabled warninglist are flagged as possible false positives or known identifiers.', None, [
    {'text': 'Disabled', 'value': '0'},
    {'text': 'Enabled', 'value': '1'},
])
STATES = {'1': True, '0': False, True: True, False: False}


def warninglistPicker(options: list) -> dict:
    return PluginResponse.genActionParameter('warninglists', 'picker', 'Warninglists', 'The warninglists to enable or disable, as listed by the servers', None, options)


class ToggleWarninglist(BasePlugin):
    name = 'Toggle Warninglist'
    description = 'Enable or disable warninglists, picked from the lists the servers hold'
    icon = 'fas fa-list-check'
    category = 'Libraries'
    action_parameters = [STATUS, warninglistPicker([])]

    def actionParameters(self, servers: List[Server]) -> dict:
        listing = pluginLists.listAcross(servers, 'warninglist')
        return listing.parameters([STATUS, warninglistPicker(listing.options())])

    def preview(self, servers: List[Server], data: dict) -> dict:
        state = {'1': True, '0': False}.get(data.get('enabled'))
        if state is None:
            raise PreviewError('Choose whether the warninglists must be enabled or disabled')
        picked = pluginLists.pickedValues(data.get('warninglists'))
        if not picked:
            raise PreviewError('Choose at least one of the warninglists')
        return pluginLists.previewToggle(servers, 'warninglist', picked, state, mispOps.warninglistKey)

    def action(self, server: Server, data: Optional[dict] = None) -> PluginResponse:
        data = data or {}
        state = STATES.get(data.get('enabled'))
        if state is None:
            return ErrorPluginResponse({}, ['Choose whether the warninglists must be enabled or disabled'])
        names = selectedOnly(data.get('warninglists'), server, data)
        if not isinstance(names, list) or not [name for name in names if isinstance(name, str) and name.strip()]:
            return ErrorPluginResponse({}, ['Choose at least one warninglist'])
        return setWarninglists(server, [name for name in names if isinstance(name, str) and name.strip()], state)


def setWarninglists(server: Server, names: List[str], state: bool) -> PluginResponse:
    """Lists already as asked count as done. The others are changed in one request, then read again: MISP answers
    that it saved them as soon as one of them was saved"""
    done, attempt = ('enabled', 'enable') if state else ('disabled', 'disable')
    try:
        before = mispOps.warninglists(server)
    except mispOps.MispOpError as e:
        return FailPluginResponse({}, [e.message])

    successes, errors, toChange = [], [], []
    for key, name in dict((mispOps.warninglistKey(name), name.strip()) for name in names).items():
        warninglist = before.get(key)
        if warninglist is None:
            errors.append(f'{name} - Could not find warninglist `{name}`')
        elif warninglist['enabled'] == state:
            successes.append(warninglist['name'])
        else:
            toChange.append(key)

    if toChange:
        try:
            mispOps.setWarninglistsEnabled(server, [before[key]['id'] for key in toChange], state)
            after = mispOps.warninglists(server)
        except mispOps.MispOpError as e:
            errors.extend(f"{before[key]['name']} - {e.message}" for key in toChange)
        else:
            for key in toChange:
                if key in after and after[key]['enabled'] == state:
                    successes.append(before[key]['name'])
                else:
                    errors.append(f"{before[key]['name']} - MISP did not {attempt} it")
    return toggleOutcome(done, 'warninglists', successes, errors, attempt=attempt)
