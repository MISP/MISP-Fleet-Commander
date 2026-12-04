"""A small client of MISP's REST API, as a site admin of one lab instance"""

import time
from typing import Optional

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class MispError(Exception):
    def __init__(self, instance: str, method: str, path: str, status: int, answer):
        super().__init__(f'{instance}: {method} {path} → {status}: {str(answer)[:600]}')
        self.status = status
        self.answer = answer


class Misp:
    def __init__(self, name: str, url: str, key: str):
        self.name = name
        self.url = url.rstrip('/')
        self.key = key
        self.session = requests.Session()
        self.session.verify = False
        self.session.headers.update({'Authorization': key, 'Accept': 'application/json',
                                     'Content-Type': 'application/json'})

    def request(self, method: str, path: str, body=None, accept=(200,), timeout: float = 120,
                key: Optional[str] = None):
        headers = {'Authorization': key} if key is not None else None
        response = self.session.request(method, f'{self.url}{path}', json=body, timeout=timeout, headers=headers)
        try:
            answer = response.json()
        except ValueError:
            answer = response.text
        if response.status_code not in accept:
            raise MispError(self.name, method, path, response.status_code, answer)
        return answer

    def get(self, path: str, **kwargs):
        return self.request('GET', path, **kwargs)

    def post(self, path: str, body=None, **kwargs):
        return self.request('POST', path, {} if body is None else body, **kwargs)

    def wait_ready(self, timeout: float = 600) -> str:
        """The instance's version, once its API answers"""
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                return self.get('/servers/getVersion', timeout=10)['version']
            except (requests.RequestException, MispError, KeyError, TypeError) as e:
                last = e
                time.sleep(5)
        raise TimeoutError(f'{self.name} did not answer within {timeout} s: {last}')
