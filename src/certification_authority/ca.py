"""
The Certification Authority.

  python3 ca.py init
      creates the root of the CA and the TLS identity of the CA service, in the folders next to this file:
        init/privKey/ca_privKey.key              root private key (secret, never leaves the CA)
        init/pubKey/ca_pubKey.pem                root public key
        init/cert/ca_cert.crt                    root certificate (give it to everyone)
        tls/privKey/ca_server_privKey.key        private key of the CA service
        tls/pubKey/ca_server_pubKey.pem          public key of the CA service
        tls/cert/ca_server_cert.crt              certificate of the CA service, with name "ca"

  python3 ca.py new-process
      creates a new process instance id (random, 20 digits) and writes it in src/.env as PROCESS_INSTANCE_ID;
      every new id is also logged in processes.txt

  python3 ca.py serve [--host 0.0.0.0] [--port 5080]
      listens for CSRs over TLS, checks them with approve(), and returns the signed certificates

  --dir <folder>    (before the command) another base folder for the CA files instead of the one of this file
  --env <file>      (before the command) the .env file, default src/.env
  --roles <file>    (before the command) the roles file, default json_files/roles.json

Every issued certificate is also stored in issued/<serial>.pem and listed in issued/index.txt.

The channel to the CA authenticates only the CA: whoever asks for a first certificate does not have one yet.
"""
import argparse
import datetime
import json
import os
import re
import secrets
import sys
import threading

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

# pki.py and tls_channel.py live in src/utils/, next to this file's folder
PKI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "utils"))
sys.path.insert(0, PKI_DIR)

import pki          # noqa: E402
import tls_channel  # noqa: E402

CA_NAME = "MARTSIA Certification Authority"
SERVICE_NAME = "ca"     # the name clients check when they connect to the CA
DEFAULT_DIR = os.path.dirname(os.path.abspath(__file__))
# the settings file: the one in MARTSIA_ENV (e.g. src/.env.tests for the tests), otherwise src/.env
DEFAULT_ENV = os.path.abspath(os.environ.get("MARTSIA_ENV") or os.path.join(DEFAULT_DIR, "..", ".env"))
DEFAULT_ROLES = os.path.normpath(os.path.join(DEFAULT_DIR, "..", "..", "json_files", "roles.json"))
PROCESS_INSTANCE_MIN = 10_000_000_000_000_000_000      # process instance ids have 20 digits, as before
PROCESS_INSTANCE_MAX = 18_446_744_073_709_551_615
_DNS_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_index_lock = threading.Lock()


def paths(base):
    """Where every file of the CA lives, inside the base folder."""
    return {
        "ca_privKey": os.path.join(base, "init", "privKey", "ca_privKey.key"),
        "ca_pubKey": os.path.join(base, "init", "pubKey", "ca_pubKey.pem"),
        "ca_cert": os.path.join(base, "init", "cert", "ca_cert.crt"),
        "ca_server_privKey": os.path.join(base, "tls", "privKey", "ca_server_privKey.key"),
        "ca_server_pubKey": os.path.join(base, "tls", "pubKey", "ca_server_pubKey.pem"),
        "ca_server_cert": os.path.join(base, "tls", "cert", "ca_server_cert.crt"),
        "issued": os.path.join(base, "issued"),
    }


def _save_public_key(private_key, path):
    """Write the public key that matches `private_key` as PEM (it is public: no special permissions)."""
    with open(path, "wb") as f:
        f.write(private_key.public_key().public_bytes(serialization.Encoding.PEM,
                                                      serialization.PublicFormat.SubjectPublicKeyInfo))


def init(base):
    p = paths(base)
    for path in (p["ca_privKey"], p["ca_server_privKey"]):
        if os.path.exists(path):
            raise SystemExit(f"{path} already exists: not overwriting it")
    for path in p.values():
        os.makedirs(path if path == p["issued"] else os.path.dirname(path), exist_ok=True)

    # 1. The Certificate Authority: self-signed, valid 10 years, used only to sign other certificates
    ca_key = pki.new_private_key()
    ca_certificate = pki.issue_certificate(CA_NAME, ca_key.public_key(), "ca", ca_key, days=3650)
    pki.save_private_key(ca_key, p["ca_privKey"])
    _save_public_key(ca_key, p["ca_pubKey"])
    pki.save_pem(ca_certificate, p["ca_cert"])

    # 2. The TLS identity of the CA service, issued by the Certificate Authority like any other server
    service_key = pki.new_private_key()
    service_certificate = pki.issue_certificate(SERVICE_NAME, service_key.public_key(), "server",
                                                ca_key, ca_certificate)
    pki.save_private_key(service_key, p["ca_server_privKey"])
    _save_public_key(service_key, p["ca_server_pubKey"])
    pki.save_pem(service_certificate, p["ca_server_cert"])

    print("Created:")
    for name in ("ca_privKey", "ca_pubKey", "ca_cert", "ca_server_privKey", "ca_server_pubKey", "ca_server_cert"):
        print("  " + p[name])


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


def new_process(base, env_file):
    """A new process instance id, unpredictable (secrets, not random), written in .env as PROCESS_INSTANCE_ID."""
    process_instance = str(PROCESS_INSTANCE_MIN + secrets.randbelow(PROCESS_INSTANCE_MAX - PROCESS_INSTANCE_MIN + 1))

    with open(env_file, encoding="utf-8") as f:
        lines = [line for line in f if not line.startswith("PROCESS_INSTANCE_ID=")]
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.append(f"PROCESS_INSTANCE_ID={process_instance}\n")
    with open(env_file, "w", encoding="utf-8") as f:
        f.writelines(lines)

    with open(os.path.join(base, "processes.txt"), "a") as log:
        log.write(f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}\t{process_instance}\n")
    print(f"process instance id: {process_instance} (written in {env_file})")


def approve(request, env_file, roles_file):
    """
    The CA decides whether to sign. The rules come from two files, read again at every request
    (so a new process instance is used at once, without restarting the CA):
      .env        the authorities' names (AUTHORITYn_NAME), the readers' addresses (<ROLE>_ADDRESS)
                  and the current process instance (PROCESS_INSTANCE_ID, created by `ca.py new-process`)
      roles.json  the attributes each role is entitled to, e.g. "MANUFACTURER": "MANUFACTURER@AUTH1"

    request: {"use", "name", "address", "attributes", "process_instance"}
    Returns (True, "") or (False, "reason for the rejection").
    """
    env = read_env(env_file)

    # An authority: only the names in .env (AUTH1 -> auth1), so nobody else gets "auth1", and nobody gets "ca"
    if request["use"] == "server":
        authorities = [value.lower() for key, value in env.items() if re.fullmatch(r"AUTHORITY\d+_NAME", key)]
        if request["name"] not in authorities:
            return False, f"'{request['name']}' is not an authority (the authorities are {authorities})"
        if request["address"] or request["attributes"] or request["process_instance"]:
            return False, "an authority's certificate carries no address, attributes or process instance"
        return True, ""

    # A reader: a role of roles.json, in the current process instance, with exactly that role's attributes
    current = env.get("PROCESS_INSTANCE_ID")
    if not current:
        return False, "there is no process instance yet: the CA must create one (sh ca.sh new-process)"
    if request["process_instance"] != current:
        return False, f"the process instance must be the current one, {current}"
    if not request["address"]:
        return False, "a reader's certificate must contain its address"

    with open(roles_file, encoding="utf-8") as f:
        roles = json.load(f)
    # The role is the requested name (manufacturer -> MANUFACTURER), and its address must be the one in .env
    role = next((r for r in roles if r.lower() == request["name"]), None)
    if role is None:
        return False, f"'{request['name']}' is not a role of roles.json (the roles are {[r.lower() for r in roles]})"
    if env.get(f"{role}_ADDRESS") != request["address"]:
        return False, (f"the address {request['address']} is not {role}_ADDRESS in .env "
                       f"({env.get(f'{role}_ADDRESS')})")
    entitled = roles[role] if isinstance(roles[role], list) else [roles[role]]
    if sorted(request["attributes"]) != sorted(entitled):
        return False, f"{role} is entitled to exactly these attributes: {','.join(entitled)}"
    return True, ""


def _record(certificate, use, issued_dir):
    """Keep a copy of every issued certificate and one line per certificate in the index."""
    serial = format(certificate.serial_number, "x")
    pki.save_pem(certificate, os.path.join(issued_dir, serial + ".pem"))
    info = pki.read_certificate(certificate)
    line = "{}\t{}\t{}\t{}\t{}\t{}\t{}\n".format(
        datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        serial, use, info["name"], info["address"] or "-", ",".join(info["attributes"]) or "-",
        info["process_instance"] or "-")
    with _index_lock, open(os.path.join(issued_dir, "index.txt"), "a") as index:
        index.write(line)
    return serial


def serve(base, host, port, env_file, roles_file):
    p = paths(base)
    for path in (p["ca_privKey"], p["ca_cert"], p["ca_server_privKey"], p["ca_server_cert"]):
        if not os.path.exists(path):
            raise SystemExit(f"Missing {path}: create the CA first (ca.sh init)")
    ca_key = pki.load_private_key(p["ca_privKey"])
    ca_certificate = pki.load_certificate(p["ca_cert"])
    os.makedirs(p["issued"], exist_ok=True)

    def handle(channel, peer):
        def reject(reason):
            channel.send({"status": "rejected", "reason": reason})
            print(f"[REJECTED] {peer}: {reason}", flush=True)

        message = channel.receive()
        if message.get("type") != "certificate_request":
            return reject("unknown message type")

        use = message.get("use")
        if use not in ("client", "server"):
            return reject("use must be 'client' or 'server'")

        try:
            csr = pki.csr_from_pem(message.get("csr", ""))
            requested = pki.read_csr(csr)
        except ValueError as error:
            return reject(f"unreadable CSR: {error}")

        # The CSR must be signed with the private key matching the public key it contains:
        # this proves that the requester holds that key
        if not csr.is_signature_valid:
            return reject("the CSR is not signed with the key it contains")
        public_key = csr.public_key()
        if not isinstance(public_key, ec.EllipticCurvePublicKey) or public_key.curve.name != "secp256r1":
            return reject("the key must be an elliptic-curve key on P-256")
        if not requested["name"]:
            return reject("the CSR has no name")
        if use == "server" and not _DNS_LABEL.match(requested["name"]):
            return reject("a server name must be lowercase letters, digits and hyphens (e.g. authority1)")

        try:
            approved, reason = approve(dict(requested, use=use), env_file, roles_file)
        except (OSError, ValueError) as error:
            print(f"[ERROR] {peer}: cannot read the rules: {error}", flush=True)
            return reject("the CA cannot read its rules (.env, roles.json)")
        if not approved:
            return reject(reason)

        # From the CSR the CA takes only the public key and the approved name, address and attributes:
        # validity, usage and every other extension are decided by the CA
        certificate = pki.issue_certificate(requested["name"], public_key, use, ca_key, ca_certificate,
                                            address=requested["address"], attributes=requested["attributes"],
                                            process_instance=requested["process_instance"])
        serial = _record(certificate, use, p["issued"])
        channel.send({"status": "issued", "certificate": pki.to_pem(certificate)})
        print(f"[ISSUED] {peer} serial={serial} {use} name={requested['name']} "
              f"address={requested['address']} attributes={requested['attributes']} "
              f"process_instance={requested['process_instance']}", flush=True)

    print(f"Rules: {env_file} and {roles_file}", flush=True)

    # TLS server with the identity "ca"; no certificate required from clients
    context = tls_channel.server_context(p["ca_server_cert"], p["ca_server_privKey"], client_ca=None)
    try:
        tls_channel.serve(host, port, context, handle)
    except OSError as error:
        raise SystemExit(f"The CA cannot listen on {host}:{port}: {error}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Certification Authority")
    parser.add_argument("--dir", default=DEFAULT_DIR, help="base folder of the CA files (default: the folder of ca.py)")
    parser.add_argument("--env", default=DEFAULT_ENV, help="the .env file (default: MARTSIA_ENV, or src/.env)")
    parser.add_argument("--roles", default=DEFAULT_ROLES, help="the roles file (default: json_files/roles.json)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create the CA")
    commands.add_parser("new-process", help="create a new process instance id and write it in .env")
    serve_parser = commands.add_parser("serve", help="sign CSRs received over TLS")
    serve_parser.add_argument("--host", default="0.0.0.0")
    serve_parser.add_argument("--port", type=int, default=5080)
    args = parser.parse_args()

    if args.command == "init":
        init(args.dir)
    elif args.command == "new-process":
        new_process(args.dir, args.env)
    else:
        serve(args.dir, args.host, args.port, args.env, args.roles)
