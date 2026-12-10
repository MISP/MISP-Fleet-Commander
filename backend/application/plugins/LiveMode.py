from typing import List, Optional, Union
from application.DBModels import Server
from application.controllers.utils import responseJson
from application.models import mispOps
from application.models.plugins import BasePlugin, ErrorPluginResponse, PluginResponse, SuccessPluginResponse, FailPluginResponse


class LiveMode(BasePlugin):
    name = 'Live Mode'
    description = 'Display and manage the status of MISP.live'
    icon = 'fas fa-tower-broadcast'
    category = 'Server state'
    action_parameters = [
        PluginResponse.genActionParameter('enabled', 'select', 'Live Mode Status', 'Live Mode OFF prevent non-site-admin users to access the instance', None, [
            {'text': 'OFF', 'value': '0'},
            {'text': 'ON', 'value': '1'},
        ]),
    ]

    def view(self, server: Server, data: Optional[dict] = {}) -> PluginResponse:
        liveMode = LiveMode.getLiveModeFromServer(server)
        data = liveMode
        return SuccessPluginResponse(data, None, 'boolean')

    def index(self, server: Server, data: Optional[dict] = {}) -> PluginResponse:
        return self.view(server, data)

    def action(self, server: Server, data: Optional[dict] = {}) -> Union[PluginResponse, List[PluginResponse]]:
        selectedState = LiveMode.chosenState(data.get('enabled'))
        if selectedState is None:
            # Never guessed: read as OFF, an empty form would lock the users out of every server it runs on
            return ErrorPluginResponse({}, ['Choose whether Live Mode must be ON or OFF'])
        return LiveMode.toggleLiveMode(server, selectedState)

    @classmethod
    def chosenState(cls, value) -> Optional[bool]:
        """ON or OFF as chosen, None when nothing (recognisable) was chosen"""
        word = str(value).strip().lower() if value is not None and not isinstance(value, bool) else value
        if word in (True, '1', 'true', 'on'):
            return True
        if word in (False, '0', 'false', 'off'):
            return False
        return None

    @classmethod
    def getLiveModeFromServer(cls, server: Server) -> Union[bool, None]:
        setting = mispOps.snapshotSettings(server.server_info).get('MISP.live')
        return None if setting is None else setting.get('value')

    @classmethod
    def toggleLiveMode(cls, server: Server, liveModeEnabled: bool = True) -> PluginResponse:
        try:
            response = mispOps.editSetting(server, 'MISP.live', liveModeEnabled)
        except mispOps.MispOpError as e:
            data = responseJson(e.response) if e.response is not None else None
            return FailPluginResponse(data if isinstance(data, dict) else {}, [e.message], None, e.response)
        data = responseJson(response)
        return SuccessPluginResponse(data if isinstance(data, dict) else {}, None, None, response)
