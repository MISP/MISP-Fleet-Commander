"""The MFC side of a live run: the lab's MISPs are servers of one fleet, refreshed for real (snapshot, link tests,
sync configuration), and the engine predicts where each event goes, through the code the API uses"""

import asyncio
import time
from typing import Dict, Optional


class Mfc:
    def __init__(self, user, fleet, servers: Dict[str, object]):
        self.user = user
        self.fleet = fleet
        self.servers = servers

    @classmethod
    def register(cls, db, instances: Dict[str, dict]) -> 'Mfc':
        from application.DBModels import Fleet, Server, User
        email = 'live-harness@lab.test'
        user = User.query.filter_by(email=email).first()
        if user is None:
            user = User(email=email, password='Password1234')
            db.session.add(user)
            db.session.commit()
        fleet = Fleet(name='Live lab', description='', user_id=user.id, timestamp=int(time.time()))
        db.session.add(fleet)
        db.session.commit()
        servers = {}
        for name, instance in instances.items():
            server = Server(name=f'lab-{name}', url=instance['url'], skip_ssl=True, user_id=user.id,
                            fleet_id=fleet.id)
            server.authkey = instance['key']
            db.session.add(server)
            servers[name] = server
        db.session.commit()
        return cls(user, fleet, servers)

    def node(self, name: str) -> str:
        return f'server:{self.servers[name].id}'

    def name(self, node: str) -> Optional[str]:
        return next((name for name, server in self.servers.items() if f'server:{server.id}' == node), None)

    def refresh(self) -> None:
        """A full refresh of every lab server, as the workers run it"""
        import application.models.servers as serverModel
        import application.models.topology as topologyModel

        async def refreshAll():
            await asyncio.gather(*[serverModel.fetchServerInfoAsync(server, {}) for server in self.servers.values()])
        asyncio.run(refreshAll())
        topologyModel.forgetGraphs(self.user.id)

    def topology(self) -> dict:
        import application.models.topology as topologyModel
        return topologyModel.topology(self.user, self.fleet.id)

    def predict(self, body: dict, mode: str) -> dict:
        import application.models.topology as topologyModel
        return topologyModel.flow(self.user, self.fleet.id, dict(body, mode=mode))

    def server_id(self, name: str) -> int:
        return self.servers[name].id
