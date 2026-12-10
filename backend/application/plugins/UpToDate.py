from typing import Optional
from application import redisModel
from application.DBModels import Server
from application.health.versions import GITHUB_LATEST_RELEASE_URL, how_far_behind, latest_release, parse_version
from application.models.plugins import BasePlugin, PluginResponse, SuccessPluginResponse


class UpToDate(BasePlugin):
    name = 'Up-To-Date'
    description = 'Check if the server is up-to-date based on the latest GitHub release'
    icon = 'far fa-arrow-alt-circle-up'
    category = 'Server state'
    githubURL = GITHUB_LATEST_RELEASE_URL

    def view(self, server: Server, data: Optional[dict] = {}) -> PluginResponse:
        upToDateStatus = UpToDate.getStatus(server)
        upToDate = upToDateStatus['up_to_date']
        data = {
            "component": "badge",
            "variant": "secondary" if upToDate is None else ("success" if upToDate else "danger"),
            "text": upToDateStatus['current'],
            "title": f"Latest release {upToDateStatus['github']}"
        }
        return SuccessPluginResponse(data, None, 'bootstrapElement')

    def index(self, server: Server, data: Optional[dict] = {}) -> PluginResponse:
        return self.view(server, data)

    @classmethod
    def queryVersion(cls, server: Server) -> str:
        """The version the last connection test got: the fleet table shows one per server, and asking each server
        again on every load made it as slow as the slowest server"""
        try:
            status = redisModel.getServerStatus(server.uuid)
        except Exception:
            status = None
        version = (status or {}).get('version') if isinstance(status, dict) else None
        return str(version) if version else '?'

    @classmethod
    def queryGithub(cls) -> str:
        return latest_release() or '?'

    @classmethod
    def tokenizeMISPVersion(cls, versionString: str) -> dict:
        version = parse_version(versionString)
        if version is None:
            return {"major": '?', "minor": '?', "patch": '?'}
        return {"major": str(version[0]), "minor": str(version[1]), "patch": str(version[2])}

    @classmethod
    def getStatus(cls, server: Server) -> dict:
        current = cls.queryVersion(server)
        github = cls.queryGithub()
        data = {
            "current": current,
            "current_tokenized": cls.tokenizeMISPVersion(current),
            "github": github,
            "github_tokenized": cls.tokenizeMISPVersion(github),
            "up_to_date": cls.isUpToDate(github, current),
        }
        return data

    @classmethod
    def isUpToDate(cls, github_version: str, current_version: str) -> Optional[bool]:
        """None when either version is unknown. A server newer than the latest release is up to date"""
        current, latest = parse_version(current_version), parse_version(github_version)
        if current is None or latest is None:
            return None
        return how_far_behind(current, latest) is None
