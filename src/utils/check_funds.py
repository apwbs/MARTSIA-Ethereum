"""
Checks, before a test, that every account that sends transactions has enough funds on the chosen network:
the CA (it deploys the contract), the Authorities and the data owners (the senders of the test messages).
Readers that send no message send no transactions.
"Enough" = the gas of that account's transactions in one test (with a margin) x the highest fee per gas
it may pay now: a node refuses (or estimates "out of gas") a transaction the balance cannot cover at that fee.

  python3 check_funds.py                                  the 4 senders of the tests (SENDERS below)
  python3 check_funds.py --sender INTERNATIONAL_SUPPLIER   only this sender (repeat --sender for more)
"""
import argparse
import os
import sys

# src/ holds the utils and authorities packages
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.settings import config                               # noqa: E402
from authorities.authorities_info import authorities_names_and_addresses  # noqa: E402
import utils.block_int as block_int                            # noqa: E402

# The data owners of the tests: each one sends one message per run
SENDERS = ["INTERNATIONAL_SUPPLIER", "MANUFACTURER", "INTERNATIONAL_CUSTOMS", "INTERNATIONAL_CARRIER"]

# Gas of one run: deploy 1.33M, each authority 4 tx = 0.41M, data owner 1 message = 0.09M.
# With Glamsterdam (EIP-8037, on Sepolia since October 2026, on Hoodi from 15 December 2026) creating state costs
# more: deploy 9.4M, each authority about 1.6M.
GAS_BUDGET = {
    "default": (1_600_000, 500_000, 150_000),
    "sepolia": (10_000_000, 2_000_000, 400_000),
    "hoodi": (10_000_000, 2_000_000, 400_000),
}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check the funds of the accounts that send transactions")
    parser.add_argument("--sender", action="append", help="a data owner, as in the settings (default: all of SENDERS)")
    args = parser.parse_args()
    senders = args.sender or SENDERS

    # Gas of one test run (CA, each authority, each data owner), with a margin
    ca_gas, authority_gas, owner_gas = GAS_BUDGET.get(block_int.NETWORK, GAS_BUDGET["default"])
    accounts = [("CA (deployer)", config("CA_ADDRESS"), ca_gas)]
    accounts += [(name, address, authority_gas) for name, address in authorities_names_and_addresses()]
    accounts += [(f"data owner {sender}", config(sender + "_ADDRESS"), owner_gas) for sender in senders]

    block_int._check_network()
    fees = block_int._fees()
    fee_per_gas = fees.get('maxFeePerGas', fees.get('gasPrice'))
    print(f"Funds on {block_int.NETWORK} (max fee now {block_int.Web3.fromWei(fee_per_gas, 'gwei'):f} gwei per gas):")
    poor = []
    for name, address, gas in accounts:
        amount = block_int.balance(address)
        needed = block_int.Web3.fromWei(gas * fee_per_gas, 'ether')
        mark = "✅" if amount >= needed else "❌"
        print(f"  {mark} {name:36} {address}  {amount} {block_int.CURRENCY} (needs at least {needed:.6f})")
        if amount < needed:
            poor.append(f"{name} ({amount} < {needed:.6f})")
    if poor:
        sys.exit(f"❌ Not enough {block_int.CURRENCY} on {block_int.NETWORK} for: {', '.join(poor)}")
