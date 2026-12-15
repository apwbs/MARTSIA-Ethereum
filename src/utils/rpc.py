"""
Connection to a blockchain through its RPC URL, shared by block_int.py (the testnets) and mainnet_costs.py
(the mainnets, read only).
"""
import time
from urllib.parse import urlsplit

import requests
from web3 import Web3
from web3.middleware import geth_poa_middleware


class RetryingProvider(Web3.HTTPProvider):
    # Public RPC providers (Alchemy, ...) limit the requests per second and answer 429 "Too Many Requests"
    # when several Authorities ask at the same moment: wait and try again instead of stopping the test
    RETRIES = 8

    def make_request(self, method, params):
        for attempt in range(self.RETRIES):
            try:
                return super().make_request(method, params)
            except requests.exceptions.RequestException as e:
                response = getattr(e, "response", None)
                status = response.status_code if response is not None else None
                if status not in (429, 502, 503, 504) or attempt == self.RETRIES - 1:
                    # The error of requests contains the URL, and with it the API key: raise it without
                    raise ConnectionError(hide_key(e, self.endpoint_uri)) from None
                time.sleep(min(2 ** attempt, 30))


def host(url):
    # The URL without path and query: in Alchemy and Infura URLs the path is the API key
    return urlsplit(url).netloc or url


def hide_key(text, url):
    # The text with the RPC URL, or only its path, replaced by the host: no API key in messages and logs
    parts = urlsplit(url)
    secret = parts.path + ("?" + parts.query if parts.query else "")
    text = str(text).replace(url, host(url))
    if len(secret) > 1:
        text = text.replace(secret, "/...")
    return text


def connect(url):
    # A web3 connection to the RPC URL, with the retries above
    w3 = Web3(RetryingProvider(url, request_kwargs={"timeout": 60}))
    # Polygon (Amoy) blocks have a longer extraData field than Ethereum's: web3 needs this to read them
    w3.middleware_onion.inject(geth_poa_middleware, layer=0)
    return w3


def to_int(value):
    # Fields that web3 does not know (gasUsedForL1 on Arbitrum, l1Fee on OP Stack) arrive as hex strings
    if value is None:
        return 0
    if isinstance(value, str):
        return int(value, 16) if value.startswith("0x") else int(value)
    return int(value)
