"""
Every interaction of MARTSIA with the blockchain: deployment of the contract, transactions and reads.

The network is chosen by NETWORK in the settings (src/.env, or the file in MARTSIA_ENV):
  ganache (default)   ganache_url below, contract address CONTRACT_ADDRESS_MARTSIA (the Wiki's setup)
  sepolia             SEPOLIA_RPC_URL,          SEPOLIA_CONTRACT_ADDRESS
  amoy                AMOY_RPC_URL,             AMOY_CONTRACT_ADDRESS
  arbitrum_sepolia    ARBITRUM_SEPOLIA_RPC_URL, ARBITRUM_SEPOLIA_CONTRACT_ADDRESS
  base_sepolia        BASE_SEPOLIA_RPC_URL,     BASE_SEPOLIA_CONTRACT_ADDRESS
  hoodi               HOODI_RPC_URL,            HOODI_CONTRACT_ADDRESS

Costs: if MARTSIA_COSTS_FILE is set, every transaction adds one line to that CSV file
(operation, sender, gas used, gas price, cost...) and its signed bytes to transactions.jsonl in the same folder
(mainnet_costs.py uses them to compute what the same transaction would cost on the mainnet).
On the rollups the cost has two parts, execution on the L2 and the L1 data:
  Arbitrum   the L1 part is already inside gas_used (l1_gas_used says how much of it)
  OP Stack   the L1 part is the separate l1_fee_wei (Base), added to cost_wei
"""
from web3 import Web3
from utils.settings import config, ENV_FILE
from utils.rpc import connect, to_int, host, hide_key
import datetime
import json
import base64
import os

# Connect to Ganache
# ganache_url = "http://127.0.0.1:7545"
ganache_url = "http://host.docker.internal:7545"

# The public testnets: chain id (checked before using the network) and currency
NETWORKS = {
    "sepolia": {"chain_id": 11155111, "currency": "ETH"},
    "amoy": {"chain_id": 80002, "currency": "POL"},
    "arbitrum_sepolia": {"chain_id": 421614, "currency": "ETH"},
    "base_sepolia": {"chain_id": 84532, "currency": "ETH"},
    "hoodi": {"chain_id": 560048, "currency": "ETH"},
}

NETWORK = config("NETWORK", default="ganache").strip().lower()
if NETWORK == "ganache":
    rpc_url = ganache_url
    CONTRACT_ADDRESS_KEY = "CONTRACT_ADDRESS_MARTSIA"
    CURRENCY = "ETH"
elif NETWORK in NETWORKS:
    rpc_url = config(f"{NETWORK.upper()}_RPC_URL")
    CONTRACT_ADDRESS_KEY = f"{NETWORK.upper()}_CONTRACT_ADDRESS"
    CURRENCY = NETWORKS[NETWORK]["currency"]
else:
    raise ValueError(f"Unknown NETWORK '{NETWORK}': use ganache, " + ", ".join(NETWORKS))

web3 = connect(rpc_url)
rpc_host = host(rpc_url)   # for messages and logs: the full URL contains the API key

compiled_contract_path = '../blockchain/build/contracts/MARTSIAEth.json'

verbose = False
_network_checked = False


def _check_network():
    # Before the first use: the RPC URL must really be the chosen network (a wrong URL would spend on another chain)
    global _network_checked
    if _network_checked:
        return
    try:
        chain_id = web3.eth.chain_id
    except Exception as e:
        raise RuntimeError(f"Cannot reach the blockchain {NETWORK} at {rpc_host}: {hide_key(e, rpc_url)}") from None
    if NETWORK in NETWORKS and chain_id != NETWORKS[NETWORK]["chain_id"]:
        raise RuntimeError(f"{rpc_host} is chain {chain_id}, not {NETWORK} ({NETWORKS[NETWORK]['chain_id']})")
    _network_checked = True


def _contract_json():
    with open(compiled_contract_path) as file:
        return json.load(file)


def _contract():
    # The deployed MARTSIA contract on the chosen network
    _check_network()
    address = config(CONTRACT_ADDRESS_KEY, default="")
    if not address or int(address, 16) == 0:
        raise RuntimeError(f"No {CONTRACT_ADDRESS_KEY} in {ENV_FILE}: deploy the contract first (sh deployment.sh)")
    return web3.eth.contract(address=address, abi=_contract_json()['abi'])


_last_nonce = {}


def get_nonce(ETH_address):
    # The next nonce of the address. The RPC provider may answer from a node one block behind, which does not count
    # the transaction just mined: never reuse a nonce this process has already used, and count the pending ones
    nonce = web3.eth.get_transaction_count(ETH_address, 'pending')
    nonce = max(nonce, _last_nonce.get(ETH_address, -1) + 1)
    _last_nonce[ETH_address] = nonce
    return nonce


def _record_cost(operation, sender, transaction_hash, tx_receipt, raw_transaction):
    # One line per transaction in the CSV file named by MARTSIA_COSTS_FILE (nothing if it is not set),
    # and the signed transaction in transactions.jsonl next to it
    path = os.environ.get("MARTSIA_COSTS_FILE")
    if not path:
        return
    gas_used = tx_receipt.gasUsed
    gas_price = tx_receipt.get('effectiveGasPrice') or web3.eth.get_transaction(transaction_hash)['gasPrice']
    gas_price = to_int(gas_price)
    l1_gas_used = to_int(tx_receipt.get('gasUsedForL1'))   # Arbitrum: part of gas_used
    l1_fee = to_int(tx_receipt.get('l1Fee'))               # OP Stack: paid on top of gas_used x gas_price
    cost_wei = gas_used * gas_price + l1_fee
    tx_hash = web3.toHex(transaction_hash)
    new_file = not os.path.exists(path)
    with open(path, 'a') as file:
        if new_file:
            file.write("timestamp_utc,network,operation,sender,tx_hash,block,gas_used,gas_price_wei,cost_wei,cost,"
                       "currency,l1_gas_used,l1_fee_wei\n")
        file.write(f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')},{NETWORK},{operation},"
                   f"{sender},{tx_hash},{tx_receipt.blockNumber},{gas_used},{gas_price},"
                   f"{cost_wei},{Web3.fromWei(cost_wei, 'ether'):f},{CURRENCY},{l1_gas_used},{l1_fee}\n")
    with open(os.path.join(os.path.dirname(os.path.abspath(path)), "transactions.jsonl"), 'a') as file:
        file.write(json.dumps({"tx_hash": tx_hash, "network": NETWORK, "operation": operation,
                               "raw": web3.toHex(raw_transaction)}) + "\n")


def __send_txt__(signed_transaction_type, operation, sender):
    # Send a signed transaction, wait until it is mined, record its cost and stop if it failed
    # (no question to the user: the scripts must stop on their own when something goes wrong)
    try:
        transaction_hash = web3.eth.send_raw_transaction(signed_transaction_type)
    except Exception as e:
        raise RuntimeError(f"Transaction not accepted by the blockchain {NETWORK} ({rpc_host}): {hide_key(e, rpc_url)}") from None
    print(f'tx_hash: {web3.toHex(transaction_hash)}')
    # (every 2 s, not every 0.1 s: four Authorities waiting at the same time would exceed the RPC request limits)
    tx_receipt = web3.eth.wait_for_transaction_receipt(transaction_hash, timeout=600, poll_latency=2)
    if verbose:
        print(tx_receipt)
    if tx_receipt.status != 1:
        raise RuntimeError(f"Transaction {web3.toHex(transaction_hash)} failed (reverted by the contract)")
    _record_cost(operation, sender, transaction_hash, tx_receipt, signed_transaction_type)
    return tx_receipt


def _fees():
    # Ganache: a simple gas price. Testnets: EIP-1559 fees with room for the base fee to rise before the
    # transaction is mined (a max fee equal to the current base fee is refused as soon as the base fee goes up).
    # The sender pays only base fee + tip: the room above it is not spent, so the measured costs stay real.
    if NETWORK == "ganache":
        return {'gasPrice': web3.eth.gas_price}
    base_fee = web3.eth.get_block('latest')['baseFeePerGas']
    tip = web3.eth.max_priority_fee
    return {'maxPriorityFeePerGas': tip, 'maxFeePerGas': 2 * base_fee + tip}


def _transaction(sender):
    # Transaction details for the sender (the gas is estimated by web3 when the transaction is built)
    return {
        'nonce': get_nonce(sender),
        'from': sender,
        **_fees()
    }


def deploy_contract(deployer_address, private_key):
    # Deploy the compiled contract (blockchain/build, from truffle compile) and return its address
    _check_network()
    contract_json = _contract_json()
    if not contract_json.get('bytecode') or contract_json['bytecode'] == '0x':
        raise RuntimeError(f"No bytecode in {compiled_contract_path}: compile the contract first (truffle compile)")
    contract = web3.eth.contract(abi=contract_json['abi'], bytecode=contract_json['bytecode'])
    message = contract.constructor().buildTransaction(_transaction(deployer_address))
    signed_transaction = web3.eth.account.sign_transaction(message, private_key)
    tx_receipt = __send_txt__(signed_transaction.rawTransaction, "deploy", deployer_address)
    return tx_receipt.contractAddress


def balance(address):
    # The balance of an address, in the network's currency
    _check_network()
    return Web3.fromWei(web3.eth.get_balance(address), 'ether')


def sendHashedElements(authority_address, private_key, process_instance_id, elements):
    # Send hashed elements to the contract
    contract = _contract()
    hashPart1 = elements[0].encode('utf-8')
    hashPart2 = elements[1].encode('utf-8')
    message = contract.functions.setElementHashed(process_instance_id, hashPart1[:32], hashPart1[32:],
                                                  hashPart2[:32], hashPart2[32:]).buildTransaction(_transaction(authority_address))
    signed_transaction = web3.eth.account.sign_transaction(message, private_key)
    __send_txt__(signed_transaction.rawTransaction, "setElementHashed", authority_address)


def retrieveHashedElements(eth_address, process_instance_id):
    # Retrieve hashed elements from the contract
    contract = _contract()
    message = contract.functions.getElementHashed(eth_address, process_instance_id).call()
    hashedg11 = message[0].decode('utf-8')
    hashedg21 = message[1].decode('utf-8')
    return hashedg11, hashedg21


def sendElements(authority_address, private_key, process_instance_id, elements):
    # Send elements to the contract
    contract = _contract()
    hashPart1 = elements[0]
    hashPart2 = elements[1]
    message = contract.functions.setElement(process_instance_id, hashPart1[:32], hashPart1[32:64],
                                            hashPart1[64:] + b'000000', hashPart2[:32], hashPart2[32:64],
                                            hashPart2[64:] + b'000000').buildTransaction(_transaction(authority_address))
    signed_transaction = web3.eth.account.sign_transaction(message, private_key)
    __send_txt__(signed_transaction.rawTransaction, "setElement", authority_address)


def retrieveElements(eth_address, process_instance_id):
    # Retrieve elements from the contract
    contract = _contract()
    message = contract.functions.getElement(eth_address, process_instance_id).call()
    g11 = message[0] + message[1]
    g11 = g11[:90]
    g21 = message[2] + message[3]
    g21 = g21[:90]
    return g11, g21


def send_parameters_link(authority_address, private_key, process_instance_id, hash_file):
    # Send the IPFS link of the public parameters
    contract = _contract()
    base64_bytes = base64.b64encode(hash_file.encode('ascii'))
    message = contract.functions.setPublicParameters(int(process_instance_id), base64_bytes[:32],
                                                     base64_bytes[32:]).buildTransaction(_transaction(authority_address))
    signed_transaction = web3.eth.account.sign_transaction(message, private_key)
    __send_txt__(signed_transaction.rawTransaction, "setPublicParameters", authority_address)


def retrieve_parameters_link(authority_address, process_instance_id):
    # Call the contract function to retrieve public parameters
    contract = _contract()
    message = contract.functions.getPublicParameters(authority_address, int(process_instance_id)).call()
    message_bytes = base64.b64decode(message)
    return message_bytes.decode('ascii')


def send_publicKey_link(authority_address, private_key, process_instance_id, hash_file):
    # Send the IPFS link of the Authority's public key
    contract = _contract()
    base64_bytes = base64.b64encode(hash_file.encode('ascii'))
    message = contract.functions.setPublicKey(int(process_instance_id), base64_bytes[:32],
                                              base64_bytes[32:]).buildTransaction(_transaction(authority_address))
    signed_transaction = web3.eth.account.sign_transaction(message, private_key)
    __send_txt__(signed_transaction.rawTransaction, "setPublicKey", authority_address)


def retrieve_publicKey_link(eth_address, process_instance_id):
    # Call the contract function to retrieve the public key
    contract = _contract()
    message = contract.functions.getPublicKey(eth_address, int(process_instance_id)).call()
    message_bytes = base64.b64decode(message)
    return message_bytes.decode('ascii')


def send_MessageIPFSLink(dataOwner_address, private_key, message_id, hash_file):
    # Send the IPFS link of an encrypted message
    contract = _contract()
    base64_bytes = base64.b64encode(hash_file.encode('ascii'))
    message = contract.functions.setIPFSLink(int(message_id), base64_bytes[:32],
                                             base64_bytes[32:]).buildTransaction(_transaction(dataOwner_address))
    signed_transaction = web3.eth.account.sign_transaction(message, private_key)
    __send_txt__(signed_transaction.rawTransaction, "setIPFSLink", dataOwner_address)


def retrieve_MessageIPFSLink(message_id):
    # Call the contract function to retrieve the IPFS link
    contract = _contract()
    message = contract.functions.getIPFSLink(int(message_id)).call()
    sender = message[0]
    message_bytes = base64.b64decode(message[1])
    ipfs_link = message_bytes.decode('ascii')
    if not ipfs_link:
        raise LookupError(f"No message with id {message_id} on the blockchain")
    return ipfs_link, sender
