import re
from typing import List, Optional, Tuple
from application.DBModels import Server
from application.models import mispOps
from application.models.plugins import BasePlugin, ErrorPluginResponse, FailPluginResponse, PluginResponse, SuccessPluginResponse


# (key, label, MISP endpoint), in the order they run
LIBRARIES = (
    ('taxonomies', 'Taxonomies', '/taxonomies/update'),
    ('galaxies', 'Galaxies', '/galaxies/update'),
    ('object_templates', 'Object templates', '/objectTemplates/update'),
    ('warninglists', 'Warninglists', '/warninglists/update'),
    ('noticelists', 'Noticelists', '/noticelists/update'),
)
LABELS = {key: label for key, label, url in LIBRARIES}
URLS = {key: url for key, label, url in LIBRARIES}

LIBRARIES_PARAMETER = dict(
    PluginResponse.genActionParameter('libraries', 'checkbox', 'Libraries', "MISP loads the versions found on each server's own disk. Newer ones come with a MISP upgrade or an update of its libraries (git submodules).", None, [
        {'text': label, 'value': key} for key, label, url in LIBRARIES
    ]),
    default_value=[key for key, label, url in LIBRARIES],
)

UP_TO_DATE = re.compile(r'up to date already', re.IGNORECASE)
NONE_UPDATED = re.compile(r'^\s*could not update any', re.IGNORECASE)
UPDATED = re.compile(r'successfully updated (\d+)', re.IGNORECASE)
NOT_UPDATED = re.compile(r'could not update (\d+)', re.IGNORECASE)


class UpdateLibraries(BasePlugin):
    name = 'Update Libraries'
    description = "Load the taxonomies, galaxies, object templates, warninglists and noticelists found on each server's disk, as MISP's update buttons do"
    icon = 'fas fa-book'
    category = 'Libraries'
    action_parameters = [LIBRARIES_PARAMETER]

    def action(self, server: Server, data: Optional[dict] = None) -> PluginResponse:
        chosen = (data or {}).get('libraries')
        if not isinstance(chosen, list) or not [key for key in chosen if key in LABELS]:
            return ErrorPluginResponse({}, ['Choose at least one library to update'])
        return updateLibraries(server, [key for key, label, url in LIBRARIES if key in chosen])


def messageOutcome(message: str) -> Tuple[Optional[str], Optional[str]]:
    """(what was done, what failed) as MISP's message says it: `Successfully updated 3 taxonomy libraries. However,
    could not update 1 taxonomy libraries.` → ('3 updated', '1 not updated')"""
    if NONE_UPDATED.search(message):
        return None, message.strip()
    if UP_TO_DATE.search(message):
        return 'up to date', None
    updated, notUpdated = UPDATED.search(message), NOT_UPDATED.search(message)
    if updated:
        return f'{updated.group(1)} updated', f'{notUpdated.group(1)} not updated' if notUpdated else None
    return 'updated', None


def templateVersions(server: Server) -> dict:
    return {uuid: template['version'] for uuid, template in mispOps.objectTemplates(server).items()}


def updateObjectTemplates(server: Server) -> Tuple[Optional[str], Optional[str]]:
    """MISP answers this update with a redirect to the templates' index, whatever it did: the templates are listed
    before and after, and the new or newer ones counted"""
    before = templateVersions(server)
    mispOps.updateLibrary(server, '/objectTemplates/update')
    after = templateVersions(server)
    changed = sum(1 for uuid, version in after.items() if version > before.get(uuid, -1))
    return (f'{changed} updated' if changed else 'up to date'), None


def updateLibrary(server: Server, key: str) -> Tuple[Optional[str], Optional[str]]:
    if key == 'object_templates':
        return updateObjectTemplates(server)
    message = mispOps.updateLibrary(server, URLS[key])
    if key == 'galaxies':
        return 'updated', None  # MISP always answers "Galaxies updated."
    return messageOutcome(message)


def updateLibraries(server: Server, keys: List[str]) -> PluginResponse:
    """One library after the other. A server that does not answer at all is left alone for the rest: each update
    would wait as long"""
    done, errors = [], []
    for i, key in enumerate(keys):
        try:
            outcome, failure = updateLibrary(server, key)
        except mispOps.MispOpError as e:
            errors.append(f'{LABELS[key]} - {e.message}')
            if e.response is None:
                errors.extend(f'{LABELS[other]} - Not tried: the server did not answer' for other in keys[i + 1:])
                break
            continue
        if outcome is not None:
            done.append(f'{LABELS[key]}: {outcome}')
        if failure is not None:
            errors.append(f'{LABELS[key]} - {failure}')
    message = ' · '.join(done) if done else 'Could not update any library.'
    data = {'message': message, 'data': {'successes': done, 'errors': errors}}
    return SuccessPluginResponse(data, errors) if done else FailPluginResponse(data, errors)
