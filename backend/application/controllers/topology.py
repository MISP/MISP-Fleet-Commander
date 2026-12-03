#!/usr/bin/env python3
"""The Strategic View of a fleet: its data-flow map, what an event would reach, what crosses its edge, which
organisations its servers disagree on, where its nodes sit"""

from flask import Blueprint, jsonify, request

import application.models.eventTrace as eventTrace
import application.models.jobs as jobModel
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
