from flask import Blueprint, current_app, jsonify

from application.controllers.instance import admin_required
import application.models.appHealth as appHealth
import application.models.appMaintenance as appMaintenance

BPappHealth = Blueprint('appHealth', __name__)


@BPappHealth.route('/instance/app/status', methods=['GET'])
@admin_required
def appStatus(user):
    return jsonify(appHealth.status())


@BPappHealth.route('/instance/app/actions/<action>', methods=['POST'])
@admin_required
def appAction(user, action):
    """Runs one maintenance action; the answer carries the status as it is afterwards"""
    if action not in appMaintenance.ACTIONS:
        return jsonify({'message': f'Unknown action {action}'}), 404
    current_app.logger.info(f'{user.email} started the maintenance action {action}')
    try:
        outcome = appMaintenance.run(action)
    except appMaintenance.MaintenanceError as e:
        current_app.logger.warning(f'Maintenance action {action} refused or failed: {e.message}')
        return jsonify({'ok': False, 'message': e.message, 'details': e.details, 'output': e.output,
                        'status': appHealth.status()}), e.status
    current_app.logger.info(f'Maintenance action {action}: {outcome["message"]}')
    outcome['status'] = appHealth.status()
    return jsonify(outcome)
