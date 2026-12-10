from typing import List, Optional

from application.DBModels import Server
from application.models import offboarding
from application.models.mispOps import MispOpError
from application.models.plugins import (BasePlugin, ErrorPluginResponse, FailPluginResponse, PluginResponse,
                                        PreviewError, SuccessPluginResponse, previewEntry, previewItem, selectionFor)


EMAIL = PluginResponse.genActionParameter('email', 'text', 'Email', 'The exact email of the person leaving. Every account with this email on the servers is listed first: nothing is changed before you run it.', 'name@example.org')
NEEDS_EMAIL = 'Enter the email of the person to offboard'


class OffboardPerson(BasePlugin):
    name = 'Offboard Person'
    description = "Disable a person's accounts on the servers, revoke their API keys and end their sessions, found by their exact email"
    icon = 'fas fa-user-slash'
    category = 'Users & organisations'
    action_parameters = [EMAIL]

    def preview(self, servers: List[Server], data: dict) -> dict:
        email = offboarding.normalisedEmail(data.get('email'))
        if email is None:
            raise PreviewError(NEEDS_EMAIL)
        found = offboarding.survey(servers, email)
        entries = []
        for server in servers:
            result = found.get(server.id, {'error': 'Not listed'})
            if 'error' in result:
                entries.append(previewEntry(server, error=result['error']))
                continue
            change, unchanged, impossible = [], [], []
            for account in result['accounts']:
                label = offboarding.accountLabel(account)
                if account['id'] == result['own_id']:
                    impossible.append(previewItem(account['id'], label, 'MFC connects to this server with this account: disabling it would cut MFC off'))
                    continue
                try:
                    keyCount, keysError = len(offboarding.activeKeys(server, account['id'])), None
                except MispOpError as e:
                    keyCount, keysError = None, e.message
                detail = offboarding.describe(account, keyCount, keysError)
                if account['disabled'] and keyCount == 0:
                    unchanged.append(previewItem(account['id'], label, detail))
                    continue
                flag = 'sync account' if account['sync'] else ('site admin' if account['site_admin'] else None)
                change.append(previewItem(account['id'], label, detail, optional=account['sync'], flag=flag,
                                          action=offboarding.plan(account, keyCount)))
            entries.append(previewEntry(server, change, unchanged, impossible))
        return {'servers': entries}

    def action(self, server: Server, data: Optional[dict] = None) -> PluginResponse:
        data = data or {}
        email = offboarding.normalisedEmail(data.get('email'))
        if email is None:
            return ErrorPluginResponse({}, [NEEDS_EMAIL])
        try:
            accounts, ownId = offboarding.accountsOn(server, email)
        except MispOpError as e:
            return FailPluginResponse({}, [e.message])
        if not accounts:
            return SuccessPluginResponse({'message': 'No account with this email on this server',
                                          'data': {'successes': [], 'errors': []}})

        targets, skipped, errors = picked(accounts, ownId, selectionFor(server, data))
        successes, disabled = [], []
        for account in targets:
            done, failed, notes = offboarding.offboard(server, account)
            label = offboarding.accountLabel(account)
            if done:
                noted = f" ({'; '.join(notes)})" if notes else ''
                successes.append(f"{label}: {', '.join(done)}{noted}")
            if 'disabled' in done:
                disabled.append(account)
            errors.extend(f'{label} - {error}' for error in failed)
        errors.extend(confirmDisabled(server, email, disabled))

        message = f"Offboarded {len(targets)} account{'s' if len(targets) != 1 else ''}"
        if skipped:
            message += f', {len(skipped)} left as is'
        if errors:
            message += f". {len(errors)} error{'s' if len(errors) != 1 else ''}"
        result = {'message': message, 'data': {'successes': successes, 'errors': errors, 'skipped': skipped}}
        return FailPluginResponse(result, errors) if errors else SuccessPluginResponse(result)


def picked(accounts: List[dict], ownId: int, selection: Optional[List[str]]):
    """(accounts to offboard, those left as is, errors). With a preview's selection, only the accounts picked that
    still have this email; without one (a job made through the API), every account but the sync ones. MFC's own
    account never"""
    targets, skipped, errors = [], [], []
    byId = {str(account['id']): account for account in accounts}
    for account in accounts:
        label = offboarding.accountLabel(account)
        if account['id'] == ownId:
            skipped.append(f"{label}: MFC's own account on this server")
        elif selection is None and account['sync']:
            skipped.append(f'{label}: sync account, not picked')
        elif selection is not None and str(account['id']) not in selection:
            skipped.append(f"{label}: {'sync account, ' if account['sync'] else ''}not picked")
        else:
            targets.append(account)
    for key in selection or []:
        if key not in byId:
            errors.append(f'#{key} - no account with this email any more')
    return targets, skipped, errors


def confirmDisabled(server: Server, email: str, targets: List[dict]) -> List[str]:
    """The accounts MISP said it disabled but still shows enabled, read back"""
    if not targets:
        return []
    try:
        after = {account['id']: account for account in offboarding.accountsOn(server, email)[0]}
    except MispOpError as e:
        return [f'Could not read the accounts back: {e.message}']
    return [f'{offboarding.accountLabel(account)} - MISP did not disable it' for account in targets
            if account['id'] in after and not after[account['id']]['disabled']]
