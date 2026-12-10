#!/usr/bin/env python3

import json
from pprint import pprint
from marshmallow import EXCLUDE, INCLUDE, RAISE, Schema, ValidationError, fields, pre_load, validates_schema
from marshmallow_sqlalchemy import ModelConversionError, SQLAlchemyAutoSchema, fields as mafields
from sqlalchemy import event
from sqlalchemy.orm import mapper

from application import db, snapshotCopies
from application.DBModels import Server, Fleet, User, UserSettings
from application.baseModel import BaseModel


class BaseSchema(SQLAlchemyAutoSchema):
    class Meta:
        sqla_session = db.session
        include_relationships = True
        load_instance = True


class UserSchema(BaseSchema):

    hashed_password = fields.Str(load_only=True)
    password = fields.Str(load_only=True)
    # API keys are only shown once, in the response that generates them, and only their hash is stored
    has_apikey = fields.Boolean(dump_only=True)
    is_admin = fields.Boolean(dump_only=True)
    # user_settings = mafields.Nested(lambda: UserSettingSchema(), many=True, dump_only=True)
    user_settings = mafields.Nested(lambda: UserSettingSchema(), many=True, dump_only=True)

    class Meta(BaseSchema.Meta):
        include_relationships = False
        model = User
        exclude = ('apikey_hash', )
        unknown = EXCLUDE


class UserSettingSchema(BaseSchema):

    _value = fields.Str(load_only=True)
    # value = fields.Str()
    value = fields.Method("json_or_string")

    def json_or_string(self, obj):
        if obj.name in UserSettings.settings_to_json:
            return obj.value
        else:
            return str(obj.value)
    class Meta(BaseSchema.Meta):
        include_relationships = True
        model = UserSettings
        unknown = EXCLUDE


class FleetSchema(BaseSchema):

    server_count = fields.Integer(dump_only=True)
    servers = mafields.Nested(lambda: ServerSchema(exclude=('fleet', 'server_info', )), many=True, dump_only=True)
    watched_timestamp = fields.Integer(dump_only=True)
    monitored_timestamp = fields.Integer(dump_only=True)

    class Meta(BaseSchema.Meta):
        model = Fleet
        unknown = EXCLUDE


def existOrNone(data):
    return

def authkeyHint(authkey):
    """Masked form of an authkey that is safe to show: only its last 4 characters"""
    if not authkey:
        return None
    return f"••••{authkey[-4:]}"


class ServerSchema(BaseSchema):

    # The authkey never leaves the backend; clients only get a masked hint
    authkey = fields.Str(load_only=True, allow_none=True)
    authkey_hint = fields.Function(lambda server: authkeyHint(server.authkey), dump_only=True)
    has_authkey = fields.Function(lambda server: bool(server.authkey), dump_only=True)
    fleet = mafields.Nested(lambda: FleetSchema(exclude=('servers', )), many=False)
    # server_info = mafields.Nested(lambda: ServerQuerySchema, many=False)
    server_info = fields.Nested(lambda: ServerQuerySchema, validate=existOrNone, load_default=None)
    connection_status = fields.Dict(dump_only=True, allow_none=True)
    watched_timestamp = fields.Integer(dump_only=True)

    class Meta(BaseSchema.Meta):
        model = Server
        exclude = ('authkey_enc', )
        unknown = INCLUDE


# What lists of servers show (fleet table, Strategic View, Connections page): see `snapshotCopies.light`. The server
# page asks for the whole snapshot on its own (`/servers/queryInfo/<id>`)
lightServerInfo = snapshotCopies.light


def dumpServerList(servers) -> list:
    """Servers as lists show them: each with its snapshot reduced to what lists show (its light copy), its connection
    test and the time it was last watched. Those come from one read of every server's, not one read each (and not
    the whole snapshot of each)"""
    from application import redisModel
    servers = list(servers)
    uuids = [server.uuid for server in servers]
    dumped = serversListSchema.dump(servers)
    infos = redisModel.getServerInfosLight(uuids)
    statuses = redisModel.getServerStatuses(uuids)
    watched = redisModel.getServerWatchedTimestamps(uuids)
    for data, info, status, watchedAt in zip(dumped, infos, statuses, watched):
        # Shaped as `ServerQuerySchema` dumped it
        data['server_info'] = {key: info[key] for key in ('timestamp', 'query_result', 'light') if key in info} \
            if isinstance(info, dict) else info
        data['connection_status'] = status
        data['watched_timestamp'] = watchedAt
    return dumped


class ServerQuerySchema(Schema):
    timestamp = fields.Integer()
    query_result = fields.Dict()


class PluginSchema(Schema):
    id = fields.Str()
    name = fields.Str()
    filename = fields.Str()
    icon = fields.Str()
    category = fields.Str()
    description = fields.Str()
    features = fields.Dict()
    action_parameters = fields.List(fields.Dict())
    quickActionMeta = fields.Dict()


class TaskSchema(Schema):
    id = fields.UUID()
    status = fields.Str()
    message = fields.Str()


serverSchema = ServerSchema()
serversSchema = ServerSchema(many=True)

# What `dumpServerList` attaches itself
serversListSchema = ServerSchema(many=True, exclude=('server_info', 'connection_status', 'watched_timestamp'))
# A server named by an event or a search result: its snapshot travels on its own, if at all
serverSchemaWithoutInfo = ServerSchema(exclude=('server_info', ))
serversSchemaWithoutInfo = ServerSchema(exclude=('server_info', ), many=True)

userSchema = UserSchema()
usersSchema = UserSchema(many=True)

userSettingSchema = UserSettingSchema()
userSettingsSchema = UserSettingSchema(many=True)

serverQuerySchema = ServerQuerySchema()
serverQuerysSchema = ServerQuerySchema(many=True)

fleetSchema = FleetSchema()
fleetsSchema = FleetSchema(many=True)

pluginSchema = PluginSchema()
pluginsSchema = PluginSchema(many=True)

taskSchema = TaskSchema()
tasksSchema = TaskSchema(many=True)
