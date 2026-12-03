#!/usr/bin/env python3
"""The Strategic View of a fleet: its data-flow map, what an event would reach, what crosses its edge, which
organisations its servers disagree on, where its nodes sit"""

from flask import Blueprint, jsonify, request

import application.models.eventTrace as eventTrace
import application.models.jobs as jobModel
import application.models.syncLinks as syncLinks
import application.models.topology as topologyModel
from application.controllers.instance import token_required
from application.models.userJobs import JobError

BPtopology = Blueprint('topology', __name__)


def refused(error: topologyModel.TopologyError):
    return jsonify({'error': error.message}), error.status


@BPtopology.route('/fleets/<int:fleet_id>/topology', methods=['GET'])
@token_required
def topology(user, fleet_id):
    """The fleet's servers and their neighbours, the edges data flows along (with the mechanisms behind each), what
    the map points out (cut-offs, sharing group gaps). Built from the stored data: no MISP is asked"""
    try:
        return jsonify(topologyModel.topology(user, fleet_id))
    except topologyModel.TopologyError as e:
        return refused(e)


@BPtopology.route('/fleets/<int:fleet_id>/flow', methods=['POST'])
@token_required
def flow(user, fleet_id):
    """Where an event published on a server would go: `{source, org?, distribution, sharing_group?, tags?, mode?}`"""
    try:
        return jsonify(topologyModel.flow(user, fleet_id, request.get_json(silent=True)))
    except topologyModel.TopologyError as e:
        return refused(e)


@BPtopology.route('/fleets/<int:fleet_id>/trace', methods=['POST'])
@token_required
def trace(user, fleet_id):
    """Look a real event up on every server of the user: `{uuid}` (or any text holding it). Answers 202 with the
    queued job (kind `event_trace`), whose results say what each server holds"""
    body = request.get_json(silent=True)
    try:
        job = eventTrace.create(user, fleet_id, body.get('uuid') if isinstance(body, dict) else None)
    except JobError as e:
        return jsonify({'error': e.message}), e.status
    return jsonify({'job_id': job.id, 'job': jobModel.serializeJob(job, withResults=True)}), 202


@BPtopology.route('/fleets/<int:fleet_id>/boundary', methods=['GET'])
@token_required
def boundary(user, fleet_id):
    """What crosses the edge of the servers the viewer manages: per mechanism between one of their servers and a server
    or an organisation they don't manage, what it lets out or in and through which filters"""
    try:
        return jsonify(topologyModel.boundary(user, fleet_id))
    except topologyModel.TopologyError as e:
        return refused(e)


@BPtopology.route('/fleets/<int:fleet_id>/organisations', methods=['GET'])
@token_required
def organisations(user, fleet_id):
    """The organisations the fleet's servers don't agree on (one name under several UUIDs, one UUID under several
    names) and the flows of the map that carry them into a server where their name belongs to another UUID"""
    try:
        return jsonify(topologyModel.organisations(user, fleet_id))
    except topologyModel.TopologyError as e:
        return refused(e)


# Sync links set up from the map

def syncLinkCall(call, fleet_id, queued: bool = False):
    try:
        if queued:
            job = call(fleet_id)
            return jsonify({'job_id': job.id, 'job': jobModel.serializeJob(job, withResults=True)}), 202
        return jsonify(call(fleet_id))
    except syncLinks.SyncLinkError as e:
        return jsonify({'error': e.message}), e.status
    except topologyModel.TopologyError as e:
        return refused(e)


@BPtopology.route('/fleets/<int:fleet_id>/sync-links/ends', methods=['GET'])
@token_required
def syncLinkEnds(user, fleet_id):
    """Which nodes of the map a link can be drawn between, and why not: `{nodes: {key: {ok, reason}}}`"""
    return syncLinkCall(lambda fleetId: syncLinks.ends(user, fleetId), fleet_id)


@BPtopology.route('/fleets/<int:fleet_id>/sync-links/plan', methods=['POST'])
@token_required
def syncLinkPlan(user, fleet_id):
    """What a link drawn from `source` to `target` would write and carry: `{source, target, mechanism (push | pull),
    both?, paused?, email?, role_id?, url?, name?, extras?, options?, self_signed?, internal?}`. Nothing is written"""
    body = request.get_json(silent=True)
    return syncLinkCall(lambda fleetId: syncLinks.plan(user, fleetId, body), fleet_id)


@BPtopology.route('/fleets/<int:fleet_id>/sync-links', methods=['POST'])
@token_required
def syncLinkCreate(user, fleet_id):
    """Set the planned link up (the plan's body, planned again here): 202 with the queued `sync_link` job"""
    body = request.get_json(silent=True)
    return syncLinkCall(lambda fleetId: syncLinks.create(user, fleetId, body), fleet_id, queued=True)


@BPtopology.route('/fleets/<int:fleet_id>/sync-links/remove-plan', methods=['POST'])
@token_required
def syncLinkRemovePlan(user, fleet_id):
    """What removing the entry behind a push or pull would stop, change and lose: `{mechanism}`"""
    body = request.get_json(silent=True)
    return syncLinkCall(lambda fleetId: syncLinks.removePlan(user, fleetId, body), fleet_id)


@BPtopology.route('/fleets/<int:fleet_id>/sync-links/remove', methods=['POST'])
@token_required
def syncLinkRemove(user, fleet_id):
    """Remove it (`{mechanism, mode: delete | turn_off}`): 202 with the queued `sync_link` job"""
    body = request.get_json(silent=True)
    return syncLinkCall(lambda fleetId: syncLinks.remove(user, fleetId, body), fleet_id, queued=True)


@BPtopology.route('/fleets/<int:fleet_id>/sync-links/undo-plan', methods=['POST'])
@token_required
def syncLinkUndoPlan(user, fleet_id):
    """What undoing a setup would delete and stop: `{job_id}`"""
    body = request.get_json(silent=True)
    return syncLinkCall(lambda fleetId: syncLinks.undoPlan(user, fleetId, body), fleet_id)


@BPtopology.route('/fleets/<int:fleet_id>/sync-links/undo', methods=['POST'])
@token_required
def syncLinkUndo(user, fleet_id):
    """Undo a setup (`{job_id}`): 202 with the queued `sync_link` job"""
    body = request.get_json(silent=True)
    return syncLinkCall(lambda fleetId: syncLinks.undo(user, fleetId, body), fleet_id, queued=True)


@BPtopology.route('/fleets/<int:fleet_id>/layout', methods=['GET'])
@token_required
def layout(user, fleet_id):
    try:
        return jsonify(topologyModel.layout(user, fleet_id))
    except topologyModel.TopologyError as e:
        return refused(e)


@BPtopology.route('/fleets/<int:fleet_id>/layout', methods=['PUT'])
@token_required
def saveLayout(user, fleet_id):
    """`{positions: {<node key>: {x, y}}, replace?}`: moves those nodes, or replaces the whole layout (Re-arrange)"""
    try:
        return jsonify(topologyModel.saveLayout(user, fleet_id, request.get_json(silent=True)))
    except topologyModel.TopologyError as e:
        return refused(e)
