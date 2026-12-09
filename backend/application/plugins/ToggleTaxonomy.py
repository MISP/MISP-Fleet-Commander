from typing import List, Optional, Union
from application.DBModels import Server
from application.models import mispOps, pluginLists
from application.models.plugins import BasePlugin, ErrorPluginResponse, FailPluginResponse, PluginResponse, toggleOutcome, PreviewError, selectedOnly


STATUS = PluginResponse.genActionParameter('enabled', 'select', 'Status', 'Status `Enabled` ensures a taxonomy is enabled and all its tags are created.', None, [
    {'text': 'Disabled', 'value': '0'},
    {'text': 'Enabled', 'value': '1'},
])


def taxonomyPicker(options: list) -> dict:
    # The key says UUID but holds namespaces: kept, so that earlier jobs can still be retried
    return PluginResponse.genActionParameter('taxonomies_uuid', 'picker', 'Taxonomies', 'The taxonomies to have their status changed, as listed by the servers', None, options)


class ToggleTaxonomy(BasePlugin):
    name = 'Toggle Taxonomy'
    description = 'Allow to enable or disable the selected taxonomy'
    icon = 'fas fa-tags'
    category = 'Libraries'
    action_parameters = [STATUS, taxonomyPicker([])]

    def actionParameters(self, servers: List[Server]) -> dict:
        listing = pluginLists.listAcross(servers, 'taxonomy')
        return listing.parameters([STATUS, taxonomyPicker(listing.options())])

    def preview(self, servers: List[Server], data: dict) -> dict:
        state = {'1': True, '0': False}.get(data.get('enabled'))
        if state is None:
            raise PreviewError('Choose whether the taxonomies must be enabled or disabled')
        picked = pluginLists.pickedValues(data.get('taxonomies_uuid'))
        if not picked:
            raise PreviewError('Choose at least one of the taxonomies')
        return pluginLists.previewToggle(servers, 'taxonomy', picked, state, str.strip)

    def action(self, server: Server, data: Optional[dict] = {}) -> Union[PluginResponse, List[PluginResponse]]:
        state = data.get('enabled', None)
        if state is not None:
            state = True if state == '1' else False
        namespace = selectedOnly(data.get('taxonomies_uuid', []), server, data)
        result = ToggleTaxonomy.toggleTaxonomy(server, state, namespace)
        return result

    @classmethod
    def toggleTaxonomy(cls, server: Server, state: bool, taxonomies: List[str]) -> PluginResponse:
        if state is None or taxonomies is None:
            return ErrorPluginResponse({}, [f'Invalid parameters (namespace: `{taxonomies}`, state: `{state}`)'])
        try:
            onServer = mispOps.taxonomies(server)
        except mispOps.MispOpError as e:
            return FailPluginResponse({}, [e.message])

        successes, errors = [], []
        for taxonomy in taxonomies:
            if taxonomy not in onServer:
                errors.append(f'{taxonomy} - Could not find taxonomy with name `{taxonomy}`')
                continue
            try:
                mispOps.setTaxonomyEnabled(server, onServer[taxonomy]['id'], state)
                successes.append(taxonomy)
            except mispOps.MispOpError as e:
                errors.append(f'{taxonomy} - {e.message}')
        return toggleOutcome('enabled' if state else 'disabled', 'taxonomies', successes, errors,
                             attempt='enable' if state else 'disable')
