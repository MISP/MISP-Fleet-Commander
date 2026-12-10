# import time
# from abc import ABC, abstractmethod

from collections import defaultdict
import time
from typing import List, Literal, Optional, Union
import json
from application import flaskApp
from application.DBModels import Server
from requests import Response as requestsResponse


class PluginResponse:

    def __init__(self, status: str, data: dict, errors: Optional[List] = [], component: Optional[str] = None, request: Optional[requestsResponse] = None):
        self.status = status
        self.data = data
        self.errors = errors
        self.component = component
        self.requestsResponse = request

    def response(self) -> dict:
        response = {
            'status': self.status,
            'data': self.data,
        }
        if self.errors:
            response['error'] = self.errors
        if self.component:
            response['component'] = self.component
        if self.requestsResponse is not None:
            response['request_response'] = {
                'timestamp': int(time.time()),
                'headers': dict(self.requestsResponse.headers),
                'status_code': self.requestsResponse.status_code,
                'reason': self.requestsResponse.reason,
                'elapsed_time': str(self.requestsResponse.elapsed),
                'url': self.requestsResponse.url,
            }

        return response

    def genActionParameter(
        key: str,
        type: Literal['select', 'checkbox', 'textarea', 'text', 'input', 'picker'],
        label: Optional[str],
        description: Optional[str] = '',
        placeholder: Optional[str] = '',
        options: Optional[dict] = {}
    ) -> dict:
        return {
            'key': key,
            'type': type,
            'label': label if label is not None else key,
            'description': description,
            'placeholder': placeholder,
            'options': options,
        }

    def __iter__(self):
        yield from self.__dict__.items()

    def to_dict(self):
        return self.__dict__

    def __str__(self):
        return str(type(self)) + json.dumps(dict(self), ensure_ascii=False)

    def __repr__(self):
        return self.__str__()
    
    def to_json(self):
        return json.dumps(dict(self), ensure_ascii=False)


class SuccessPluginResponse(PluginResponse):
    def __init__(self, data: Union[dict, list], errors: Optional[List] = [], component: Optional[str] = None, request: Optional[requestsResponse] = None):
        super().__init__('success', data, errors, component, request)

class FailPluginResponse(PluginResponse):
    def __init__(self, data: Union[dict, list], errors: Optional[List] = [], component: Optional[str] = None, request: Optional[requestsResponse] = None):
        super().__init__('fail', data, errors, component, request)

class ErrorPluginResponse(PluginResponse):
    def __init__(self, data: dict, errors: Optional[List] = [], component: Optional[str] = None, request: Optional[requestsResponse] = None):
        super().__init__('error', data, errors, component, request)


def toggleOutcome(done: str, noun: str, successes: List[str], errors: List[str], attempt: str = 'change') -> PluginResponse:
    """The response of a plugin that changed several items on one server, e.g. `enabled` 3 `taxonomies`. Any error
    is listed, and a success with errors counts as failed for jobs: the server is not in the requested state.
    `attempt`: the verb when nothing could be done (`Could not create any users`)"""
    message = f'Successfully {done} {len(successes)} {noun}.' if successes else f'Could not {attempt} any {noun}.'
    if errors:
        message += f' {len(errors)} {noun} could not be {done}'
    data = {'message': message, 'data': {'successes': successes, 'errors': errors}}
    return SuccessPluginResponse(data, errors) if successes else FailPluginResponse(data, errors)


class PreviewError(Exception):
    """A form the plugin can't preview (a missing field, say): its message is shown to the user"""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def previewItem(key, label: str, detail: str = '', optional: bool = False, flag: Optional[str] = None,
                action: Optional[str] = None) -> dict:
    """One thing a preview lists on a server. `optional`: a change left out unless the user ticks it. `flag`: a short
    warning shown next to it (`sync account`). `action`: what the run would do to it, when `detail` says how it is"""
    item = {'key': str(key), 'label': label, 'detail': detail}
    if optional:
        item['optional'] = True
    if flag:
        item['flag'] = flag
    if action:
        item['action'] = action
    return item


def previewEntry(server: Server, change: Optional[List[dict]] = None, unchanged: Optional[List[dict]] = None,
                 impossible: Optional[List[dict]] = None, error: Optional[str] = None) -> dict:
    """A server's part of a preview: what would change, what already is as asked, what can't be done there. `error`:
    the server could not be previewed at all"""
    entry = {'server_id': server.id, 'name': server.name, 'change': change or [], 'unchanged': unchanged or [],
             'impossible': impossible or []}
    if error:
        entry['error'] = error
    return entry


def selectionFor(server: Server, data: Optional[dict]) -> Optional[List[str]]:
    """The keys of the changes picked on this server in the preview the run follows, or None when the run follows
    no preview (a job made through the API). A run never acts beyond them"""
    selection = (data or {}).get('preview_selection')
    if not isinstance(selection, dict):
        return None
    keys = selection.get(str(server.id), selection.get(server.id, []))
    return [str(key) for key in keys] if isinstance(keys, list) else []


def selectedOnly(values, server: Server, data: Optional[dict]) -> list:
    """The values the run may act on, on this server: those picked in the preview when the run follows one"""
    selection = selectionFor(server, data)
    values = values if isinstance(values, list) else []
    if selection is None:
        return values
    return [value for value in values if isinstance(value, str) and value.strip() in selection]


class PluginNotification:

    class Severity:
        NA = 0
        LOW = 1
        MEDIUM = 2
        HIGH = 3

    def __init__(
        self,
        title: str,
        severity: Optional[Union[int, None]] = 0,
        timestamp: Optional[Union[int, None]] = None,
        origin: Optional[str] = '',
        data: Optional[dict] = {}
    ) -> List[dict]:
        self.title = title
        self.severity = severity if severity is not None else PluginNotification.Severity.NA
        self.timestamp = timestamp if timestamp is not None else int(time.time())
        self.origin = origin
        self.data = data

    def __iter__(self):
        yield from self.__dict__.items()

    def to_dict(self):
        return self.__dict__

    def __str__(self):
        return json.dumps(dict(self), ensure_ascii=False)

    def __repr__(self):
        return self.__str__()
    
    def to_json(self):
        return self.__str__()


class BasePlugin:
    id = 'unamed-plugin'
    name = 'Unamed plugin'
    description = ''
    icon = 'fas fa-plugin'
    # The group the plugin is listed under on the home page
    category = 'Other'
    abstract_class = False
    disabled = False
    action_parameters = []
    quickActionName = 'Unamed quick action'
    quickActionIcon = 'question-mark'
    quickActionVariant = ''

    def __init__(self):
        self.name = type(self).name if type(self).name != BasePlugin.name else BasePlugin.name
        self.id = type(self).id if type(self).id != BasePlugin.id else self.name.replace(' ', '-').lower()
        self.description = type(self).description if type(self).description != BasePlugin.description else BasePlugin.description
        self.icon = type(self).icon if type(self).icon != BasePlugin.icon else BasePlugin.icon
        self.action_parameters = type(self).action_parameters if type(self).action_parameters != BasePlugin.action_parameters else BasePlugin.action_parameters

    def view(self, server: Server, data: Optional[dict]) -> PluginResponse:
        pass

    def index(self, servers: List[Server], data: Optional[dict]) -> PluginResponse:
        pass
    
    def notifications(self, server: Server, data: Optional[dict]) -> PluginResponse:
        pass

    def action(self, servers: List[Server], data: Optional[dict]) -> PluginResponse:
        pass

    def quickAction(self, servers: List[Server], data: Optional[dict]) -> PluginResponse:
        pass

    def actionParameters(self, servers: List[Server]) -> dict:
        """The action's parameters for these servers, for a plugin whose choices depend on what the servers hold
        (see `application.models.pluginLists`): {action_parameters, listed, unlisted: [{server_id, name, error}]}"""
        return {'action_parameters': self.action_parameters, 'listed': len(servers), 'unlisted': []}

    def redactedParameters(self, data: dict) -> dict:
        """The action's parameters as a job shows them. Fields named after a credential are already hidden; a
        plugin hides here the secrets its own fields carry (passwords in a CSV, say)"""
        return data

    def preview(self, servers: List[Server], data: dict) -> dict:
        """What the action would do on each server with this form, before it runs: `{servers: [previewEntry(…)]}`,
        in the order of `servers`. Raise PreviewError for a form that can't be previewed. A plugin defining it is
        run from the UI only after its preview: the run targets the servers with changes, and the job's data carries
        the changes picked (`preview_selection`, see `selectionFor`)"""
        return {'servers': []}

    def introspection(self):
        return {
            'view': type(self).view != BasePlugin.view,
            'index': type(self).index != BasePlugin.index,
            'notifications': type(self).notifications != BasePlugin.notifications,
            'action': type(self).action != BasePlugin.action,
            'quickAction': type(self).quickAction != BasePlugin.quickAction,
            'dynamicParameters': type(self).actionParameters != BasePlugin.actionParameters,
            'preview': type(self).preview != BasePlugin.preview,
        }


    def __iter__(self):
        yield from self.__dict__.items()

    def to_dict(self):
        return self.__dict__

    def __str__(self):
        return json.dumps(dict(self), ensure_ascii=False)

    def __repr__(self):
        return self.__str__()
    
    def to_json(self):
        return self.__str__()


def getPluginFromID(loadedPlugins: list, pluginID: str):
    return next((plugin for plugin in loadedPlugins if plugin['id'] == pluginID), None)


# A plugin runs only for the users who enabled it (`Plugins.enabled_plugins`), whichever way it is asked for: the
# web UI, the API, a job retried or still queued after the plugin was turned off

def isEnabledFor(user_id: int, plugin) -> bool:
    from application.models.userSettings import enabledPluginIds
    return plugin['id'] in enabledPluginIds(user_id)


def enabledFor(loadedPlugins: list, user_id: int) -> list:
    from application.models.userSettings import enabledPluginIds
    enabled = set(enabledPluginIds(user_id))
    return [plugin for plugin in loadedPlugins if plugin['id'] in enabled]


def notEnabledMessage(plugin) -> str:
    return f"Plugin `{plugin['name']}` is not enabled: turn it on from the home page first"

def getAllIndexValues(loadedPlugins: list, servers: List[Server]) -> dict:
    indexValues = defaultdict(dict)
    for plugin in loadedPlugins:
        if plugin['features']['index']:
            for server in servers:
                indexValues[server.id][plugin['id']] = getIndexValue(server, plugin)
    return indexValues

def getIndexValue(server: Server, plugin) -> dict:
    pluginInstance = plugin['instance']
    try:
        indexValue = pluginInstance.index(server)
    except Exception as e:
        flaskApp.logger.error('getIndexValue failed for plugin {0}. Error: {1}'.format(plugin['id'], str(e)))
        indexValue = FailPluginResponse({}, [str(e)])
    return indexValue.response()

def getAllViewValues(loadedPlugins: list, server: Server) -> dict:
    viewValues = defaultdict(dict)
    for plugin in loadedPlugins:
        if plugin['features']['view']:
            viewValues[plugin['id']] = getViewValue(server, plugin)
    return viewValues

def getViewValue(server: Server, plugin) -> dict:
    pluginInstance = plugin['instance']
    try:
        viewValue = pluginInstance.view(server)
    except Exception as e:
        flaskApp.logger.error('getViewValue failed for plugin {0}. Error: {1}'.format(plugin['id'], str(e)))
        viewValue = FailPluginResponse({}, [str(e)])
    return viewValue.response()

def doAction(server: Server, plugin, data: Optional[dict]) -> dict:
    pluginInstance = plugin['instance']
    try:
        actionResult = pluginInstance.action(server, data)
    except Exception as e:
        flaskApp.logger.error('doAction failed for plugin {0}. Error: {1}'.format(plugin['id'], str(e)))
        actionResult = FailPluginResponse({}, [str(e)])
    return actionResult.response()

def getActionParameters(plugin, servers: List[Server]) -> dict:
    return plugin['instance'].actionParameters(servers)

def getPreview(plugin, servers: List[Server], data: dict) -> dict:
    return plugin['instance'].preview(servers, data)

def doQuickAction(server: Server, plugin, data: Optional[dict]) -> dict:
    pluginInstance = plugin['instance']
    try:
        actionResult = pluginInstance.quickAction(server, data)
    except Exception as e:
        flaskApp.logger.error('doQuickAction failed for plugin {0}. Error: {1}'.format(plugin['id'], str(e)))
        actionResult = FailPluginResponse({}, [str(e)])
    return actionResult.response()

def getNotificationForPlugin(server: Server, plugin) -> list:
    pluginInstance = plugin['instance']
    try:
        notifications = pluginInstance.notifications(server)
        notifications.data = [notificationData.to_dict() for notificationData in notifications.data]
    except Exception as e:
        flaskApp.logger.error('getNotificationForPlugin failed for plugin {0}. Error: {1}'.format(plugin['id'], str(e)))
        notifications = FailPluginResponse({}, [str(e)])
    return notifications.response()

def getAllNotifications(loadedPlugins: list, server: Server) -> dict:
    allNotifications = defaultdict(dict)
    for plugin in loadedPlugins:
        if plugin['features']['notifications']:
            allNotifications[plugin['id']] = getNotificationForPlugin(server, plugin)
    return allNotifications
