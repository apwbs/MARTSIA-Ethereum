"""
Connection to a blockchain through its RPC URL, shared by block_int.py (the testnets) and mainnet_costs.py
(the mainnets, read only).
"""
import time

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
            except requests.exceptions.HTTPError as e:
                status = e.response.status_code if e.response is not None else None
                if status not in (429, 502, 503, 504) or attempt == self.RETRIES - 1:
                    raise
                time.sleep(min(2 ** attempt, 30))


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
