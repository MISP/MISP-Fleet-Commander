from typing import List, Optional, Union
from application.DBModels import Server
from application.models import mispOps, pluginLists
from application.models.plugins import BasePlugin, ErrorPluginResponse, FailPluginResponse, PluginResponse, toggleOutcome, PreviewError, selectedOnly


# `active`, not the former `enabled` key, whose only value meant "toggle": an earlier job retried fails plainly
# instead of being read as "deactivate"
STATUS = PluginResponse.genActionParameter('active', 'select', 'Status', 'Status `Active` ensures the object templates are active, `Inactive` that they are not. Templates already in that state are left as they are.', None, [
    {'text': 'Inactive', 'value': '0'},
    {'text': 'Active', 'value': '1'},
])


def templatePicker(options: list) -> dict:
    return PluginResponse.genActionParameter('template_uuids', 'picker', 'Object Templates', 'The object templates to have their status changed, as listed by the servers', None, options)


class ToggleObject(BasePlugin):
    name = 'Toggle Object Template'
    description = 'Allow to activate or deactivate the selected object templates'
    icon = 'fas fa-cubes'
    category = 'Libraries'
    action_parameters = [STATUS, templatePicker([])]

    def actionParameters(self, servers: List[Server]) -> dict:
        listing = pluginLists.listAcross(servers, 'object_template')
        return listing.parameters([STATUS, templatePicker(listing.options())])

    def preview(self, servers: List[Server], data: dict) -> dict:
        state = {'1': True, '0': False}.get(data.get('active'))
        if state is None:
            raise PreviewError('Choose whether the object templates must be active or inactive')
        picked = pluginLists.pickedValues(data.get('template_uuids'))
        if not picked:
            raise PreviewError('Choose at least one of the object templates')
        return pluginLists.previewToggle(servers, 'object_template', picked, state, mispOps.uuidKey)

    def action(self, server: Server, data: Optional[dict] = {}) -> Union[PluginResponse, List[PluginResponse]]:
        state = data.get('active', None)
        state = None if state not in ('0', '1') else state == '1'
        template_uuids = selectedOnly(data.get('template_uuids', []), server, data)
        return ToggleObject.setTemplates(server, state, template_uuids)

    @classmethod
    def setTemplates(cls, server: Server, active: Optional[bool], template_uuids: list) -> PluginResponse:
        if active is None:
            return ErrorPluginResponse({}, ['Choose whether the object templates must be active or inactive'])
        if template_uuids is None:
            return ErrorPluginResponse({}, [f'Invalid parameters (templates: `{template_uuids}`)'])
        try:
            onServer = mispOps.objectTemplates(server)
        except mispOps.MispOpError as e:
            return FailPluginResponse({}, [e.message])

        successes, errors = [], []
        for template_uuid in template_uuids:
            if onServer.get(mispOps.uuidKey(template_uuid)) is None:
                errors.append(f'{template_uuid} - Could not find template with name or UUID `{template_uuid}`')
                continue
            try:
                mispOps.setObjectTemplateActive(server, template_uuid, active, onServer)
                successes.append(template_uuid)
            except mispOps.MispOpError as e:
                errors.append(f'{template_uuid} - {e.message}')
        return toggleOutcome('activated' if active else 'deactivated', 'templates', successes, errors,
                             attempt='activate' if active else 'deactivate')
