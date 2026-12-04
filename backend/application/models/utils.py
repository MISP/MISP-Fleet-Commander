#!/usr/bin/env python3

import time
from urllib.parse import urljoin
import aiohttp
import asyncio

import nest_asyncio  # Make the asyncio's event loop re-entrant
nest_asyncio.apply()


def defaultMispTimeout() -> int:
    """Seconds a request may take in total when its caller sets no limit: the configured `misp_request_timeout`
    plus the time to connect, like synchronous requests. Without it, a server that drops packets held a worker for
    5 minutes per request"""
    from application.controllers.utils import MISP_CONNECT_TIMEOUT, mispReadTimeout
    return MISP_CONNECT_TIMEOUT + mispReadTimeout()


async def asyncFetcher(server, urls, timeout=None) -> list[dict]:
    timeout = defaultMispTimeout() if timeout is None else timeout
    headers = {
        "Authorization": server.authkey,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    async def fetch(session, url, skip_ssl, headers, timeout_sec) -> dict:
        timer = time.perf_counter()
        timeout = aiohttp.ClientTimeout(total=timeout_sec)
        try:
            async with session.get(
                url, headers=headers, ssl=not skip_ssl, timeout=timeout
            ) as response:
                try:
                    result = await response.json()
                    if type(result) is dict:
                        result["_latency"] = time.perf_counter() - timer
                        result["_status_code"] = response.status
                except aiohttp.ContentTypeError:
                    result = await response.text()
                    result = {"text": result}
                return result
        except aiohttp.ClientConnectorError as e:
            result = {"error": "Connection Error: " + str(e)}
        except asyncio.TimeoutError as e:
            result = {"error": f"Timeout Exception ({timeout_sec}s)"}
        except Exception as e:
            result = {"error": f"Unhandled Exception: `{str(type(e))}` {str(e)}"}
        return result

    # For TCP connection to close and do the cleanup. asyncio internal need to change (see aiohttp/issues/1925)
    connector = aiohttp.TCPConnector(force_close=True, enable_cleanup_closed=True)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [fetch(session, urljoin(server.url, url), server.skip_ssl, headers, timeout) for url in urls]
        results = await asyncio.gather(*tasks)
        return results


async def asyncFetcherManyServer(servers, url, resultCallback, timeout=None, max_concurrency=None, connect_timeout=None):
    """`connect_timeout`: how long a server may take to accept the connection, so that one that never answers
    fails early instead of holding the others' answers for the whole `timeout`"""
    timeout = defaultMispTimeout() if timeout is None else timeout
    base_headers = {
        "Authorization": '---',
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    async def fetch(session, url, headers, server_id, skip_ssl, timeout_sec, resultCallback):
        timer = time.perf_counter()
        timeout = aiohttp.ClientTimeout(total=timeout_sec, sock_connect=connect_timeout)
        result = None
        try:
            async with session.get(url, headers=headers, ssl=not skip_ssl, timeout=timeout) as response:
                try:
                    result = await response.json()
                    if type(result) is dict:
                        result['_latency'] = time.perf_counter() - timer
                        result['_status_code'] = response.status
                except aiohttp.ContentTypeError:
                    result = await response.text()
        except aiohttp.ClientConnectorError as e:
            result = {"error": "Connection Error: " + str(e)}
        except aiohttp.ConnectionTimeoutError:
            result = {"error": f"Connection timeout ({connect_timeout}s)" if connect_timeout else f"Timeout Exception ({timeout_sec}s)"}
        except (aiohttp.ServerTimeoutError, asyncio.TimeoutError):
            result = {"error": f"Timeout Exception ({timeout_sec}s)"}
        except Exception as e:
            result = { "error": f"Unhandled Exception: `{type(e)}` {str(e)}" }
        resultCallback(server_id, result)
        return result

    semaphore = asyncio.Semaphore(max_concurrency) if max_concurrency else None

    async def limitedFetch(*args):
        if semaphore is None:
            return await fetch(*args)
        async with semaphore:
            return await fetch(*args)

    # For TCP connection to close and do the cleanup. asyncio internal need to change (see aiohttp/issues/1925)
    connector = aiohttp.TCPConnector(force_close=True, enable_cleanup_closed=True)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = []
        for server in servers:
            headers = dict(base_headers)
            headers['Authorization'] = server.authkey
            tasks.append(limitedFetch(session, urljoin(server.url, url), headers, server.id, server.skip_ssl, timeout, resultCallback))
        results = await asyncio.gather(*tasks)
        return results
