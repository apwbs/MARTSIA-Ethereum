"""
Asks the CA for every certificate of a MARTSIA run, with request_certificate.py:
  - one per authority in .env (AUTHORITYn_NAME, e.g. AUTH1 -> auth1), saved in src/authorities/<name>/
  - one per role in roles.json, saved in src/users/<role>/, with:
        address           <ROLE>_ADDRESS in .env
        attributes        the role's attributes in roles.json
        process instance  PROCESS_INSTANCE_ID in .env (created by the CA with sh ca.sh new-process)

It only saves typing: the CA still checks every request against .env and roles.json.
In a real deployment every authority and reader would run request_certificate.py on its own machine.

  python3 request_all_certificates.py                  authorities and readers
  python3 request_all_certificates.py --readers        only the readers (e.g. after sh ca.sh new-process)
  python3 request_all_certificates.py --authorities    only the authorities
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))          # src/users
SRC = os.path.dirname(HERE)                                # src
REQUEST = os.path.join(HERE, "request_certificate.py")
# the settings file: the one in MARTSIA_ENV (e.g. src/.env.tests for the tests), otherwise src/.env
DEFAULT_ENV = os.path.abspath(os.environ.get("MARTSIA_ENV") or os.path.join(SRC, ".env"))
DEFAULT_ROLES = os.path.normpath(os.path.join(SRC, "..", "json_files", "roles.json"))


def read_env(env_file):
    """KEY -> value from the .env file (quotes removed; a later line wins, as in python-decouple)."""
    values = {}
    with open(env_file, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def request(arguments, ca_options):
    """Run request_certificate.py; stop everything at the first certificate that is not issued."""
    result = subprocess.run([sys.executable, REQUEST] + arguments + ca_options)
    if result.returncode != 0:
        raise SystemExit(f"\n❌ No certificate for {arguments[1]}: the other requests were not made")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Request the certificates of all authorities and readers")
    parser.add_argument("--authorities", action="store_true", help="only the authorities")
    parser.add_argument("--readers", action="store_true", help="only the readers")
    parser.add_argument("--env", default=DEFAULT_ENV)
    parser.add_argument("--roles", default=DEFAULT_ROLES)
    parser.add_argument("--ca-host", default="127.0.0.1")
    parser.add_argument("--ca-port", default="5080")
    args = parser.parse_args()
    both = not args.authorities and not args.readers
    ca_options = ["--ca-host", args.ca_host, "--ca-port", str(args.ca_port)]

    env = read_env(args.env)

    if both or args.authorities:
        names = [value.lower() for key, value in env.items() if re.fullmatch(r"AUTHORITY\d+_NAME", key)]
        for name in names:
            print(f"\n== authority {name}")
            request(["--name", name, "--use", "server", "--dir", os.path.join(SRC, "authorities")], ca_options)

    if both or args.readers:
        process_instance = env.get("PROCESS_INSTANCE_ID")
        if not process_instance:
            raise SystemExit("PROCESS_INSTANCE_ID is not in .env: the CA must create it first (sh ca.sh new-process)")
        with open(args.roles, encoding="utf-8") as f:
            roles = json.load(f)
        for role, attributes in roles.items():
            attributes = attributes if isinstance(attributes, list) else [attributes]
            print(f"\n== reader {role.lower()}")
            address = env.get(f"{role}_ADDRESS")
            if not address:
                raise SystemExit(f"\n❌ {role}_ADDRESS is not in .env")
            request(["--name", role.lower(), "--use", "client", "--dir", HERE,
                     "--address", address, "--attributes", ",".join(attributes),
                     "--process-instance", process_instance], ca_options)

    print("\n✅ All certificates issued")
