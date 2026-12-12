"""
Summary of the costs recorded in a CSV file by block_int.py (MARTSIA_COSTS_FILE), as a Markdown table:
for every network, every operation with the number of transactions, the gas and the cost.

  python3 costs_report.py test_results/2026-12-12/costs.csv
"""
import csv
import sys
from collections import defaultdict
from decimal import Decimal

WEI = Decimal(10) ** 18
GWEI = Decimal(10) ** 9


def amount(wei):
    # wei -> ETH/POL in plain decimal notation (no 1.3E-10)
    text = f"{Decimal(wei) / WEI:.18f}".rstrip("0")
    return text + "0" if text.endswith(".") else text

# The order of the operations in a MARTSIA run
ORDER = ["deploy", "setElementHashed", "setElement", "setPublicParameters", "setPublicKey", "setIPFSLink"]

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 costs_report.py <costs.csv>")
    try:
        with open(sys.argv[1], newline="") as f:
            rows = list(csv.DictReader(f))
    except FileNotFoundError:
        sys.exit(f"No costs recorded: {sys.argv[1]} does not exist")

    networks = defaultdict(lambda: defaultdict(list))
    for row in rows:
        networks[row["network"]][row["operation"]].append(row)

    for network, operations in networks.items():
        currency = next(iter(operations.values()))[0]["currency"]
        print(f"## {network}\n")
        print(f"| Operation | Transactions | Gas per transaction (avg) | Gas (total) | Gas price (gwei, avg) | Cost ({currency}) |")
        print("|---|---:|---:|---:|---:|---:|")
        total_tx, total_gas, total_cost = 0, 0, 0
        for operation in sorted(operations, key=lambda o: ORDER.index(o) if o in ORDER else len(ORDER)):
            items = operations[operation]
            gas = sum(int(r["gas_used"]) for r in items)
            cost = sum(int(r["cost_wei"]) for r in items)
            price = Decimal(cost) / gas / GWEI if gas else Decimal(0)
            print(f"| {operation} | {len(items)} | {gas // len(items)} | {gas} | {price:.9f} | {amount(cost)} |")
            total_tx, total_gas, total_cost = total_tx + len(items), total_gas + gas, total_cost + cost
        print(f"| **Total** | **{total_tx}** | | **{total_gas}** | | **{amount(total_cost)}** |\n")
