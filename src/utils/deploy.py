"""
Deploys MARTSIA's contract on the chosen network (NETWORK) and writes its address in the settings file.
Run by deployment.sh, after truffle compile.

The deployer is always the Certification Authority, with its blockchain account CA_ADDRESS / CA_PRIVATEKEY
(an Ethereum account, separate from the CA's certificate key).
"""
import os
import re
import sys

# src/ holds the utils package
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.settings import config, ENV_FILE  # noqa: E402
import utils.block_int as block_int          # noqa: E402


def write_setting(key, value):
    # Replace the line KEY=... in the settings file, or add it at the end
    with open(ENV_FILE, encoding="utf-8") as f:
        lines = f.readlines()
    line = f'{key}="{value}"\n'
    found = False
    for i, existing in enumerate(lines):
        if re.match(rf"^{re.escape(key)}\s*=", existing):
            lines[i] = line
            found = True
    if not found:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(line)
    with open(ENV_FILE, "w", encoding="utf-8") as f:
        f.writelines(lines)


if __name__ == "__main__":
    deployer = config("CA_ADDRESS", default="")
    private_key = config("CA_PRIVATEKEY", default="")
    if not deployer or not private_key:
        sys.exit(f"❌ CA_ADDRESS and CA_PRIVATEKEY are not in {ENV_FILE}: the CA deploys the contract")

    print(f"Network: {block_int.NETWORK} ({block_int.rpc_host}), deployer: the CA {deployer}")
    address = block_int.deploy_contract(deployer, private_key)
    write_setting(block_int.CONTRACT_ADDRESS_KEY, address)
    print(f"Contract deployed at {address} ({block_int.CONTRACT_ADDRESS_KEY} in {ENV_FILE})")
