from typing import List, Optional, Union
from application.DBModels import Server
from application.models import mispOps, pluginLists
from application.models.plugins import BasePlugin, ErrorPluginResponse, FailPluginResponse, PluginResponse, toggleOutcome, PreviewError, selectedOnly


STATUS = PluginResponse.genActionParameter('enabled', 'select', 'Status', 'Status `Enabled` ensures the galaxy is enabled.', None, [
    {'text': 'Disabled', 'value': '0'},
    {'text': 'Enabled', 'value': '1'},
])


def galaxyPicker(options: list) -> dict:
    return PluginResponse.genActionParameter('galaxies_uuid', 'picker', 'Galaxies', 'The galaxies to have their status changed, as listed by the servers', None, options)


class ToggleGalaxy(BasePlugin):
    name = 'Toggle Galaxy'
    description = 'Allow to enable or disable the selected galaxy'
    icon = 'fas fa-earth-americas'
    category = 'Libraries'
    action_parameters = [STATUS, galaxyPicker([])]

    def actionParameters(self, servers: List[Server]) -> dict:
        listing = pluginLists.listAcross(servers, 'galaxy')
        return listing.parameters([STATUS, galaxyPicker(listing.options())])

    def preview(self, servers: List[Server], data: dict) -> dict:
        state = {'1': True, '0': False}.get(data.get('enabled'))
        if state is None:
            raise PreviewError('Choose whether the galaxies must be enabled or disabled')
        picked = pluginLists.pickedValues(data.get('galaxies_uuid'))
        if not picked:
            raise PreviewError('Choose at least one of the galaxies')
        return pluginLists.previewToggle(servers, 'galaxy', picked, state, mispOps.uuidKey)

    def action(self, server: Server, data: Optional[dict] = {}) -> Union[PluginResponse, List[PluginResponse]]:
        state = data.get('enabled', None)
        if state is not None:
            state = True if state == '1' else False
        galaxies_uuid = selectedOnly(data.get('galaxies_uuid', []), server, data)
        result = ToggleGalaxy.toggleGalaxies(server, state, galaxies_uuid)
        return result

    @classmethod
    def toggleGalaxies(cls, server: Server, state: bool, galaxies_uuid: list) -> PluginResponse:
        if state is None or galaxies_uuid is None:
            return ErrorPluginResponse({}, [f'Invalid parameters (galaxies: `{galaxies_uuid}`, state: `{state}`)'])
        try:
            onServer = mispOps.galaxies(server)
        except mispOps.MispOpError as e:
            return FailPluginResponse({}, [e.message])

        successes, errors = [], []
        for galaxy_uuid in galaxies_uuid:
            found = onServer.get(mispOps.uuidKey(galaxy_uuid))
            if found is None:
                errors.append(f'{galaxy_uuid} - Could not find galaxy with name or UUID `{galaxy_uuid}`')
                continue
            try:
                mispOps.setGalaxyEnabled(server, found['id'], state)
                successes.append(galaxy_uuid)
            except mispOps.MispOpError as e:
                errors.append(f'{galaxy_uuid} - {e.message}')
        return toggleOutcome('enabled' if state else 'disabled', 'galaxies', successes, errors,
                             attempt='enable' if state else 'disable')
