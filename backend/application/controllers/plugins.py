from flask import Blueprint, request, jsonify
# from flask import current_app as app
import application
from application import flaskApp
from application.DBModels import Server
from application.marshmallowSchemas import pluginsSchema
import application.models.servers as serverModel
import application.models.plugins as pluginsModel
from application.controllers.instance import token_required


BPplugins = Blueprint('plugins', __name__)


@BPplugins.route('/plugins/index', methods=['GET'])
@token_required
def index(user):
    # Every loaded plugin, enabled or not: the Plugins page lists them so that the user can enable them
    return pluginsSchema.dump(application.loadedPlugins or [])


def enabledPlugins(user) -> list:
    return pluginsModel.enabledFor(application.loadedPlugins or [], user.id)

@BPplugins.route('/plugins/indexValues/<int:fleet_id>', methods=['GET'])
@token_required
def indexValues(user, fleet_id=None):
    servers = serverModel.indexForUser(user, fleet_id)
    if servers:
        allIndexValues = pluginsModel.getAllIndexValues(enabledPlugins(user), servers)
        return allIndexValues
    else:
        return jsonify([])

@BPplugins.route('/plugins/viewValues/<int:server_id>', methods=['GET'])
@token_required
def viewValues(user, server_id):
    server = serverModel.getForUser(user, server_id)
    if server:
        allViewValues = pluginsModel.getAllViewValues(enabledPlugins(user), server)
        return allViewValues
    else:
        return jsonify([])


def runPluginInline(user, server_id, plugin_id, quick):
    """Run a plugin's action on one server, recorded as a one-server job. Answers in the plugin response format"""
    from application.controllers.websocket import socketEmitter
    import application.models.jobRunner as jobRunner
    server = serverModel.getForUser(user, server_id)
    if server is None:
        return jsonify([])
    plugin = pluginsModel.getPluginFromID(application.loadedPlugins or [], plugin_id)
    if plugin is None:
        return jsonify({'status': 'fail', 'data': {}, 'error': [f'Unknown plugin `{plugin_id}`']}), 404
    if not pluginsModel.isEnabledFor(user.id, plugin):
        return jsonify({'status': 'fail', 'data': {}, 'error': [pluginsModel.notEnabledMessage(plugin)]}), 403
    if quick:
        kind, label = 'plugin_quick_action', plugin['quickActionMeta']['quickActionName']
    else:
        kind, label = 'plugin_action', plugin['name']
    unit = jobRunner.runInline(user, kind, server, {'plugin_id': plugin_id, 'data': request.json},
                               title=f'{label} on {server.name}', emitter=socketEmitter)
    if isinstance(unit.response, dict):
        return jsonify(unit.response)
    return jsonify({'status': 'fail', 'data': {}, 'error': [unit.summary]})


@BPplugins.route('/plugins/actionParameters/<plugin_id>', methods=['POST'])
@token_required
def actionParameters(user, plugin_id):
    """The action's parameters for the servers it is about to run on (`{"server_ids": [...]}`), for plugins whose
    choices are listed from the servers themselves"""
    import application.models.userJobs as userJobs
    plugin = pluginsModel.getPluginFromID(application.loadedPlugins or [], plugin_id)
    if plugin is None or not plugin['features'].get('action'):
        return jsonify({'error': f'Unknown plugin `{plugin_id}`'}), 404
    if not pluginsModel.isEnabledFor(user.id, plugin):
        return jsonify({'error': pluginsModel.notEnabledMessage(plugin)}), 403
    try:
        body = request.get_json(silent=True)
        serverIds = userJobs.parseServerIds(body.get('server_ids') if isinstance(body, dict) else None)
        servers = userJobs.ownedServers(user, serverIds)
    except userJobs.JobError as e:
        return jsonify({'error': e.message}), e.status
    try:
        return jsonify(pluginsModel.getActionParameters(plugin, servers))
    except Exception as e:
        flaskApp.logger.error('actionParameters failed for plugin {0}. Error: {1}'.format(plugin_id, str(e)))
        return jsonify({'error': f'Could not get the parameters of `{plugin_id}`: {e}'}), 500


@BPplugins.route('/plugins/preview/<plugin_id>', methods=['POST'])
@token_required
def preview(user, plugin_id):
    """What the action would do on each server (`{"server_ids": [...], "data": {...}}`), before it runs"""
    import application.models.userJobs as userJobs
    plugin = pluginsModel.getPluginFromID(application.loadedPlugins or [], plugin_id)
    if plugin is None or not plugin['features'].get('action') or not plugin['features'].get('preview'):
        return jsonify({'error': f'Unknown plugin `{plugin_id}`, or it has no preview'}), 404
    if not pluginsModel.isEnabledFor(user.id, plugin):
        return jsonify({'error': pluginsModel.notEnabledMessage(plugin)}), 403
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    data = body.get('data') if body.get('data') is not None else {}
    if not isinstance(data, dict):
        return jsonify({'error': '`data` must be an object'}), 400
    try:
        servers = userJobs.ownedServers(user, userJobs.parseServerIds(body.get('server_ids')))
    except userJobs.JobError as e:
        return jsonify({'error': e.message}), e.status
    try:
        return jsonify(pluginsModel.getPreview(plugin, servers, data))
    except pluginsModel.PreviewError as e:
        return jsonify({'error': e.message}), 400
    except Exception as e:
        flaskApp.logger.error('preview failed for plugin {0}. Error: {1}'.format(plugin_id, str(e)))
        return jsonify({'error': f'Could not preview `{plugin_id}`: {e}'}), 500


@BPplugins.route('/plugins/doAction/<int:server_id>/<plugin_id>', methods=['POST'])
@token_required
def doAction(user, server_id, plugin_id):
    return runPluginInline(user, server_id, plugin_id, quick=False)


@BPplugins.route('/plugins/doQuickAction/<int:server_id>/<plugin_id>', methods=['POST'])
@token_required
def doQuickAction(user, server_id, plugin_id):
    return runPluginInline(user, server_id, plugin_id, quick=True)


@BPplugins.route('/plugins/notifications/<int:server_id>', methods=['GET'])
@token_required
def notifications(user, server_id):
    server = serverModel.getForUser(user, server_id)
    if server:
        allNotifications = pluginsModel.getAllNotifications(enabledPlugins(user), server)
        return allNotifications
    else:
        return jsonify([])
