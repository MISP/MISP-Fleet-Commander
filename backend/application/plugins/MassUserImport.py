import csv
import io
from typing import Dict, List, Optional, Tuple, Union
from application.DBModels import Server
from application.controllers.utils import mispPostRequest, mispRequestError
from application.models import mispOps
from application.models.plugins import BasePlugin, ErrorPluginResponse, PluginResponse, FailPluginResponse, toggleOutcome

# The order of the former format, so that earlier jobs still read right when retried
COLUMNS = ('email', 'password', 'organisation', 'role')
HIDDEN = '***'


class MassUserImport(BasePlugin):
    name = 'Mass User Import'
    description = 'Allow to quickly import many users'
    icon = 'fas fa-users'
    category = 'Users & organisations'
    action_parameters = [
        PluginResponse.genActionParameter('payload', 'textarea', 'Users CSV', 'One user per line: email,password,organisation,role. An empty password lets MISP generate one. Organisation and role by name or UUID, looked up on each server (an ID is the same number everywhere, but rarely the same organisation); empty for MISP\'s defaults. A first line `email,…` is skipped.', 'email,password,organisation,role'),
        PluginResponse.genActionParameter('notify', 'select', 'Notify the users', 'MISP emails each new user their credentials: its email must be set up.', None, [
            {'text': 'No', 'value': '0'},
            {'text': 'Yes', 'value': '1'},
        ]),
    ]

    def redactedParameters(self, data: dict) -> dict:
        """The passwords of the CSV are hidden from the job's shown parameters (the job keeps them encrypted to run)"""
        payload = data.get('payload')
        if not isinstance(payload, str):
            return data
        return {**data, 'payload': MassUserImport.hidePasswords(payload)}

    def action(self, server: Server, data: Optional[dict] = {}) -> Union[PluginResponse, List[PluginResponse]]:
        rows, lineErrors = MassUserImport.getUsersFromPayload(data.get('payload') or '')
        if not rows:
            return ErrorPluginResponse({}, lineErrors or ['No user to import: one per line, email,password,organisation,role'])
        notify = str(data.get('notify') or '0').strip() == '1'
        try:
            directory = Directory(server, rows)
        except mispOps.MispOpError as e:
            return FailPluginResponse({}, [e.message])

        successes, errors = [], list(lineErrors)
        for row in rows:
            try:
                user = directory.user(row, notify)
            except LookupError as e:
                errors.append(f"{row['email']} - {e}")
                continue
            result = MassUserImport.addUser(server, user)
            if result is True:
                successes.append(row['email'])
            else:
                errors.append(result)
        return toggleOutcome('created', 'users', successes, errors, attempt='create')

    @classmethod
    def getUsersFromPayload(cls, payload: str) -> Tuple[List[dict], List[str]]:
        """(rows, errors by line). Errors never quote a line: it may hold a password"""
        rows, errors = [], []
        for number, cells in enumerate(csv.reader(io.StringIO(payload)), start=1):
            cells = [cell.strip() for cell in cells]
            if not any(cells):
                continue
            if not rows and not errors and cells[0].lower() == 'email':
                continue  # A header line
            if len(cells) > len(COLUMNS):
                errors.append(f'Line {number} - {len(cells)} values, expected at most {len(COLUMNS)}: {",".join(COLUMNS)}')
                continue
            row = dict(zip(COLUMNS, cells + [''] * (len(COLUMNS) - len(cells))))
            if '@' not in row['email']:
                errors.append(f'Line {number} - The first value must be an email address')
                continue
            rows.append(row)
        return rows, errors

    @classmethod
    def hidePasswords(cls, payload: str) -> str:
        try:
            lines = []
            for cells in csv.reader(io.StringIO(payload)):
                if len(cells) > 1 and cells[1].strip() and cells[1].strip().lower() != 'password':
                    cells = [cells[0], HIDDEN, *cells[2:]]
                lines.append(cells)
            out = io.StringIO()
            csv.writer(out, lineterminator='\n').writerows(lines)
            return out.getvalue()
        except Exception:
            return HIDDEN

    @classmethod
    def addUser(cls, server: Server, user: dict):
        url = '/admin/users/add'
        result = mispPostRequest(server, url, data=user, rawResponse=True, nocache=True)
        error = mispRequestError(result)
        if error is None:
            return True
        return f"{user.get('email')} - {error}"


class Directory:
    """A server's organisations and roles, listed only when a row names one rather than giving its ID"""

    def __init__(self, server: Server, rows: List[dict]):
        def named(value: str) -> bool:
            return bool(value) and not value.isdigit()
        self.orgs: Dict[str, int] = {}
        self.roles: Dict[str, int] = {}
        if any(named(row['organisation']) for row in rows):
            for uuid, org in mispOps.organisations(server).items():
                self.orgs[uuid] = org['id']
                self.orgs.setdefault(org['name'].lower(), org['id'])
        if any(named(row['role']) for row in rows):
            for roleId, role in mispOps.roles(server).items():
                self.roles.setdefault(role['name'].lower(), roleId)

    def user(self, row: dict, notify: bool) -> dict:
        """What MISP's /admin/users/add gets. Left out, MISP chooses: a random password, the default role, the
        organisation of the key's user"""
        user = {'email': row['email']}
        if row['password']:
            if row['password'] == HIDDEN:
                raise LookupError('Its password was not kept: give it again')
            user['password'] = row['password']
            user['change_pw'] = 0
        if row['organisation']:
            user['org_id'] = self.lookup(row['organisation'], self.orgs, 'organisation')
        if row['role']:
            user['role_id'] = self.lookup(row['role'], self.roles, 'role')
        if notify:
            user['notify'] = 1
        return user

    @staticmethod
    def lookup(value: str, known: Dict[str, int], noun: str) -> int:
        if value.isdigit():
            return int(value)
        found = known.get(mispOps.uuidKey(value)) or known.get(value.lower())
        if found is None:
            raise LookupError(f'No {noun} `{value}` on this server')
        return found
