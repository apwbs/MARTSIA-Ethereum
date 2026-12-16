"""
What the transactions of a test on the testnets would have cost on the corresponding mainnet, at the same moment.

  python3 mainnet_costs.py test_results/<date and time>

Reads costs.csv and transactions.jsonl of that test (written by block_int.py), writes mainnet_costs.csv in the same
folder (one line per transaction) and prints a Markdown summary. Nothing is sent: only reads (eth_call on past
blocks), so the mainnet RPC URLs must be archive nodes (Alchemy's are).

  testnet            mainnet         cost on the mainnet
  sepolia, hoodi     Ethereum        gas used x (base fee + median tip) of the mainnet block at the same moment
  arbitrum_sepolia   Arbitrum One    execution gas x base fee of the Arbitrum One block at the same moment
                                     + L1 data, from Arbitrum One's NodeInterface at that block
  base_sepolia       Base            gas used x (base fee + median tip) of the Base block at the same moment
                                     + L1 data, from Base's GasPriceOracle.getL1Fee at that block
The gas is the one measured on the testnet (same contract, same data). In USD with the Chainlink ETH/USD price
on Ethereum at the same moment. Amoy (POL) and ganache are skipped.

Settings (MARTSIA_ENV, or src/.env): ETHEREUM_MAINNET_RPC_URL (always, for the ETH/USD price),
ARBITRUM_MAINNET_RPC_URL, BASE_MAINNET_RPC_URL (when the test used those testnets).
"""
import csv
import datetime
import json
import os
import sys
from collections import defaultdict
from decimal import Decimal

import rlp
from web3 import Web3

# src/ holds the utils package
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.settings import config, ENV_FILE  # noqa: E402
from utils.rpc import connect               # noqa: E402

MAINNET_OF = {"sepolia": "ethereum", "hoodi": "ethereum", "arbitrum_sepolia": "arbitrum", "base_sepolia": "base"}
MAINNETS = {
    "ethereum": {"name": "Ethereum", "chain_id": 1, "url_key": "ETHEREUM_MAINNET_RPC_URL"},
    "arbitrum": {"name": "Arbitrum One", "chain_id": 42161, "url_key": "ARBITRUM_MAINNET_RPC_URL"},
    "base": {"name": "Base", "chain_id": 8453, "url_key": "BASE_MAINNET_RPC_URL"},
}
ORDER = ["deploy", "setElementHashed", "setElement", "setPublicParameters", "setPublicKey", "setIPFSLink"]

NODE_INTERFACE = Web3.toChecksumAddress("0x00000000000000000000000000000000000000c8")      # Arbitrum: virtual contract, only for eth_call
GAS_PRICE_ORACLE = Web3.toChecksumAddress("0x420000000000000000000000000000000000000f")    # OP Stack predeploy
ETH_USD_FEED = Web3.toChecksumAddress("0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419")        # Chainlink ETH / USD on Ethereum
ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"

NODE_INTERFACE_ABI = [{"name": "gasEstimateL1Component", "type": "function", "stateMutability": "payable",
                       "inputs": [{"name": "to", "type": "address"}, {"name": "contractCreation", "type": "bool"},
                                  {"name": "data", "type": "bytes"}],
                       "outputs": [{"name": "gasEstimateForL1", "type": "uint64"},
                                   {"name": "baseFee", "type": "uint256"},
                                   {"name": "l1BaseFeeEstimate", "type": "uint256"}]}]
GAS_PRICE_ORACLE_ABI = [{"name": "getL1Fee", "type": "function", "stateMutability": "view",
                         "inputs": [{"name": "_data", "type": "bytes"}],
                         "outputs": [{"name": "", "type": "uint256"}]}]
FEED_ABI = [{"name": "latestRoundData", "type": "function", "stateMutability": "view", "inputs": [],
             "outputs": [{"name": "roundId", "type": "uint80"}, {"name": "answer", "type": "int256"},
                         {"name": "startedAt", "type": "uint256"}, {"name": "updatedAt", "type": "uint256"},
                         {"name": "answeredInRound", "type": "uint80"}]}]

WEI = Decimal(10) ** 18


def eth(wei):
    # wei -> ETH in plain decimal notation
    text = f"{Decimal(wei) / WEI:.18f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


class Mainnet:
    # A mainnet, read only, with a cache of the block timestamps
    def __init__(self, key):
        info = MAINNETS[key]
        url = config(info["url_key"], default="")
        if not url:
            raise SystemExit(f"❌ No {info['url_key']} in {ENV_FILE}: it is needed for {info['name']}")
        self.name = info["name"]
        self.w3 = connect(url)
        try:
            chain_id = self.w3.eth.chain_id
        except Exception as e:
            raise SystemExit(f"❌ Cannot reach {info['name']} at {info['url_key']}: {e}")
        if chain_id != info["chain_id"]:
            raise SystemExit(f"❌ {info['url_key']} is chain {chain_id}, not {info['name']} ({info['chain_id']})")
        self.timestamps = {}
        self.blocks = {}

    def timestamp(self, number):
        if number not in self.timestamps:
            self.timestamps[number] = self.w3.eth.get_block(number)["timestamp"]
        return self.timestamps[number]

    def block_at(self, ts):
        # The last block with timestamp <= ts
        if ts in self.blocks:
            return self.blocks[ts]
        latest = self.w3.eth.get_block("latest")
        if ts >= latest["timestamp"]:
            return latest["number"]
        older = max(latest["number"] - 10_000, 0)
        block_time = (latest["timestamp"] - self.timestamp(older)) / max(latest["number"] - older, 1) or 1
        low = max(latest["number"] - int((latest["timestamp"] - ts) / block_time * 1.2) - 10, 0)
        while low > 0 and self.timestamp(low) > ts:
            low = max(low - (latest["number"] - low), 0)
        high = latest["number"]
        while low < high:
            middle = (low + high + 1) // 2
            if self.timestamp(middle) <= ts:
                low = middle
            else:
                high = middle - 1
        self.blocks[ts] = low
        return low

    def fees(self, block):
        # Base fee of the block and the median tip paid in it
        history = self.w3.eth.fee_history(1, block, [50])
        base_fee = int(history["baseFeePerGas"][0])
        rewards = history.get("reward") or [[0]]
        tip = int(rewards[0][0]) if rewards and rewards[0] else 0
        return base_fee, tip


def decode(raw_hex):
    # The signed transaction -> (to or None for a deployment, data, unsigned serialization)
    raw = bytes.fromhex(raw_hex[2:] if raw_hex.startswith("0x") else raw_hex)
    if raw[0] == 2:      # EIP-1559: chainId, nonce, tip, max fee, gas, to, value, data, access list, y, r, s
        fields = rlp.decode(raw[1:])
        to, data, unsigned = fields[5], fields[7], b"\x02" + rlp.encode(fields[:9])
    elif raw[0] >= 0xc0:  # legacy: nonce, gas price, gas, to, value, data, v, r, s
        fields = rlp.decode(raw)
        to, data, unsigned = fields[3], fields[5], rlp.encode(fields[:6])
    else:
        raise ValueError(f"Unsupported transaction type {raw[0]}")
    return (Web3.toChecksumAddress("0x" + to.hex()) if to else None), data, unsigned


def eth_usd(ethereum, block):
    answer = ethereum.w3.eth.contract(address=ETH_USD_FEED, abi=FEED_ABI).functions.latestRoundData() \
        .call(block_identifier=block)[1]
    return Decimal(answer) / Decimal(10 ** 8)


def main(folder):
    costs_file = os.path.join(folder, "costs.csv")
    transactions_file = os.path.join(folder, "transactions.jsonl")
    try:
        with open(costs_file, newline="") as f:
            rows = list(csv.DictReader(f))
        with open(transactions_file) as f:
            raws = {t["tx_hash"]: t["raw"] for t in map(json.loads, f)}
    except FileNotFoundError as e:
        raise SystemExit(f"❌ {e.filename} does not exist: no transactions recorded in {folder}")

    rows = [r for r in rows if r["network"] in MAINNET_OF]
    skipped = sorted({r["network"] for r in csv.DictReader(open(costs_file, newline=""))} - set(MAINNET_OF))
    if not rows:
        print("No transactions on networks with a mainnet to compare (" + ", ".join(MAINNET_OF) + ")")
        return
    if "l1_gas_used" not in rows[0]:
        raise SystemExit(f"❌ {costs_file} was written by an older version (no L1 columns): run the test again")

    mainnets = {key: Mainnet(key) for key in {"ethereum"} | {MAINNET_OF[r["network"]] for r in rows}}
    ethereum = mainnets["ethereum"]
    out_rows = []
    for row in rows:
        if row["tx_hash"] not in raws:
            raise SystemExit(f"❌ {row['tx_hash']} is in costs.csv but not in transactions.jsonl")
        key = MAINNET_OF[row["network"]]
        mainnet = mainnets[key]
        ts = int(datetime.datetime.fromisoformat(row["timestamp_utc"]).timestamp())
        block = mainnet.block_at(ts)
        base_fee, tip = mainnet.fees(block)
        to, data, unsigned = decode(raws[row["tx_hash"]])
        gas_used, l1_gas_used = int(row["gas_used"]), int(row["l1_gas_used"] or 0)

        if key == "arbitrum":
            # Arbitrum ignores tips; the testnet's gas_used includes its own (testnet) L1 part: take it out
            execution_gas, price = gas_used - l1_gas_used, base_fee
            interface = mainnet.w3.eth.contract(address=NODE_INTERFACE, abi=NODE_INTERFACE_ABI)
            l1_gas, l2_base_fee, _ = interface.functions.gasEstimateL1Component(
                to or ZERO_ADDRESS, to is None, data).call(block_identifier=block)
            l1_cost = l1_gas * l2_base_fee
        elif key == "base":
            execution_gas, price = gas_used, base_fee + tip
            oracle = mainnet.w3.eth.contract(address=GAS_PRICE_ORACLE, abi=GAS_PRICE_ORACLE_ABI)
            l1_cost = oracle.functions.getL1Fee(unsigned).call(block_identifier=block)
        else:
            execution_gas, price, l1_cost = gas_used, base_fee + tip, 0

        execution_cost = execution_gas * price
        total = execution_cost + l1_cost
        usd = eth_usd(ethereum, ethereum.block_at(ts))
        out_rows.append({
            "timestamp_utc": row["timestamp_utc"], "testnet": row["network"], "mainnet": mainnet.name,
            "operation": row["operation"], "testnet_tx_hash": row["tx_hash"], "mainnet_block": block,
            "execution_gas": execution_gas, "gas_price_wei": price, "execution_cost_wei": execution_cost,
            "l1_data_cost_wei": l1_cost, "total_cost_wei": total, "total_cost_eth": eth(total),
            "eth_usd": f"{usd:.2f}", "total_cost_usd": f"{Decimal(total) / WEI * usd:.6f}",
        })
        # Base Sepolia still runs the pre-Glamsterdam EVM, so its execution gas is the gas Ethereum uses
        # today. Project that gas onto Ethereum mainnet at the same moment: the cost with today's rules.
        if row["network"] == "base_sepolia":
            today_block = ethereum.block_at(ts)
            today_base_fee, today_tip = ethereum.fees(today_block)
            today_price = today_base_fee + today_tip
            today_cost = execution_gas * today_price
            out_rows.append({
                "timestamp_utc": row["timestamp_utc"], "testnet": row["network"],
                "mainnet": "Ethereum (today's rules)", "operation": row["operation"],
                "testnet_tx_hash": row["tx_hash"], "mainnet_block": today_block,
                "execution_gas": execution_gas, "gas_price_wei": today_price,
                "execution_cost_wei": today_cost, "l1_data_cost_wei": 0, "total_cost_wei": today_cost,
                "total_cost_eth": eth(today_cost), "eth_usd": f"{usd:.2f}",
                "total_cost_usd": f"{Decimal(today_cost) / WEI * usd:.6f}",
            })

    with open(os.path.join(folder, "mainnet_costs.csv"), "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(out_rows[0]))
        writer.writeheader()
        writer.writerows(out_rows)

    groups = defaultdict(lambda: defaultdict(list))
    for r in out_rows:
        groups[(r["testnet"], r["mainnet"])][r["operation"]].append(r)
    for (testnet, mainnet), operations in groups.items():
        print(f"## {testnet} → {mainnet} (mainnet prices at the same moments)\n")
        print("| Operation | Transactions | Execution gas (avg) | Execution (ETH) | L1 data (ETH) | Total (ETH) | Total (USD) |")
        print("|---|---:|---:|---:|---:|---:|---:|")
        totals = [0, 0, 0, 0, Decimal(0)]
        for operation in sorted(operations, key=lambda o: ORDER.index(o) if o in ORDER else len(ORDER)):
            items = operations[operation]
            n = len(items)
            gas = sum(int(i["execution_gas"]) for i in items)
            execution = sum(int(i["execution_cost_wei"]) for i in items)
            l1 = sum(int(i["l1_data_cost_wei"]) for i in items)
            usd = sum(Decimal(i["total_cost_usd"]) for i in items)
            print(f"| {operation} | {n} | {gas // n} | {eth(execution)} | {eth(l1)} | {eth(execution + l1)} | {usd:.4f} |")
            totals = [totals[0] + n, totals[1] + gas, totals[2] + execution, totals[3] + l1, totals[4] + usd]
        print(f"| **Total** | **{totals[0]}** | | **{eth(totals[2])}** | **{eth(totals[3])}** | "
              f"**{eth(totals[2] + totals[3])}** | **{totals[4]:.4f}** |\n")
    if skipped:
        print(f"(No mainnet comparison for: {', '.join(skipped)})\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 mainnet_costs.py <test results folder>")
    main(sys.argv[1])
