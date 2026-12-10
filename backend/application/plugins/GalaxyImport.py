import json
from typing import List, Optional, Union
from application.DBModels import Server
from application.controllers.utils import mispGetRequest, mispPostRequest, mispRequestError, responseJson
from application.models.plugins import BasePlugin, ErrorPluginResponse, PluginResponse, SuccessPluginResponse, FailPluginResponse


class GalaxyImport(BasePlugin):
    name = 'Galaxy Import'
    description = 'Call the /galaxies/import endpoint with the provided data'
    icon = 'fas fa-file-import'
    category = 'Libraries'
    action_parameters = [
        PluginResponse.genActionParameter('payload', 'textarea', 'Galaxy JSON', 'The JSON of the Galaxy to import', '[{"GalaxyCluster": { ...'),
    ]

    def action(self, server: Server, data: Optional[dict] = {}) -> Union[PluginResponse, List[PluginResponse]]:
        try:
            payload = json.loads(data.get('payload') or '')
        except Exception as e:
            return ErrorPluginResponse({}, [f'Invalid JSON: {e}'])
        return GalaxyImport.importGalaxy(server, payload)

    @classmethod
    def importGalaxy(cls, server: Server, payload) -> PluginResponse:
        if not isinstance(payload, (list, dict)) or not payload:
            return ErrorPluginResponse({}, ['The JSON must hold the galaxy clusters to import, such as [{"GalaxyCluster": {…}}]'])
        return GalaxyImport.doImport(server, payload)

    @classmethod
    def doImport(cls, server: Server, payload: dict) -> PluginResponse:
        url = '/galaxies/import'
        result = mispPostRequest(server, url, data=payload, rawResponse=True, nocache=True)
        error = mispRequestError(result)
        if isinstance(result, dict):  # The request failed
            return FailPluginResponse({}, [error])
        data = responseJson(result)
        if error is not None:
            return FailPluginResponse(data, [error], None, result)
        return SuccessPluginResponse(data, None, None, result)
