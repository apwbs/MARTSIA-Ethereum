
"""
Run by whoever needs a certificate (a reader or an authority), on THEIR machine.

  1. creates their private key, if it does not exist yet
  2. builds the CSR with name, address and attributes, signed with that key
  3. sends it to the CA over TLS, checking that the other side really is the CA (thanks to ca_cert.crt)
  4. receives the certificate and checks that the CA signed it and that it holds their key

Files, inside <dir>/<name>/ (e.g. src/authorities/auth1/):
  privKey/<name>_privKey.key   private key (secret, never leaves this machine)
  pubKey/<name>_pubKey.pem     public key
  cert/<name>_cert.crt         certificate issued by the CA

ca_cert.crt must be obtained beforehand through a trusted channel (e.g. the repository).

Examples (from MARTSIA-Ethereum/pki):
  authority:  python3 request_certificate.py --name auth1 --use server --dir ../src/authorities
  reader:     python3 request_certificate.py --name manufacturer --use client --dir <folder> \\
                  --address 0x5B38Da6a701c568545dCfcB03FcB875f56beddC4 --attributes MANUFACTURER@AUTH1 \\
                  --process-instance <PROCESS_INSTANCE_ID>
"""
import argparse
import os
import re
import ssl
import sys

from cryptography.hazmat.primitives import serialization

HERE = os.path.dirname(os.path.abspath(__file__))

# pki.py and tls_channel.py live in src/utils/, next to this file's folder
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "utils")))

import pki          # noqa: E402
import tls_channel  # noqa: E402

DEFAULT_CA_CERT = os.path.normpath(os.path.join(HERE, "..", "certification_authority",
                                                "init", "cert", "ca_cert.crt"))
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")   # the name becomes a folder name: no '/', no '..'


def paths(base, name):
    """Where the files of `name` live, inside <base>/<name>/."""
    folder = os.path.join(base, name)
    return {
        "privKey": os.path.join(folder, "privKey", f"{name}_privKey.key"),
        "pubKey": os.path.join(folder, "pubKey", f"{name}_pubKey.pem"),
        "cert": os.path.join(folder, "cert", f"{name}_cert.crt"),
    }


def save_public_key(private_key, path):
    """Write the public key that matches `private_key` as PEM (it is public: no special permissions)."""
    with open(path, "wb") as f:
        f.write(private_key.public_key().public_bytes(serialization.Encoding.PEM,
                                                      serialization.PublicFormat.SubjectPublicKeyInfo))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ask the CA for a certificate")
    parser.add_argument("--name", required=True, help="name in the certificate and of the folder (e.g. auth1, manufacturer)")
    parser.add_argument("--use", choices=["client", "server"], default="client",
                        help="client for readers, server for authorities")
    parser.add_argument("--dir", default=".", help="folder in which <name>/ is created (default: the current folder)")
    parser.add_argument("--address", help="blockchain address to certify (optional)")
    parser.add_argument("--attributes", default="", help="comma-separated attributes, e.g. MANUFACTURER@AUTH1 (optional)")
    parser.add_argument("--process-instance", help="process instance id the reader takes part in (optional, digits only)")
    parser.add_argument("--ca-host", default="127.0.0.1")
    parser.add_argument("--ca-port", type=int, default=5080)
    parser.add_argument("--ca-cert", default=DEFAULT_CA_CERT, help="the CA certificate (trust anchor)")
    args = parser.parse_args()

    if not _SAFE_NAME.match(args.name):
        raise SystemExit("The name may contain only letters, digits, '_' and '-' (it becomes a folder name)")
    attributes = [a.strip() for a in args.attributes.split(",") if a.strip()]

    p = paths(args.dir, args.name)
    for kind, path in p.items():
        # privKey/ is created readable only by its owner; the other folders are public
        os.makedirs(os.path.dirname(path), mode=0o700 if kind == "privKey" else 0o777, exist_ok=True)

    # 1. Private key: created only if missing, so the certificate can be requested again with the same key
    if os.path.exists(p["privKey"]):
        private_key = pki.load_private_key(p["privKey"])
        print("Using the existing key", p["privKey"])
    else:
        private_key = pki.new_private_key()
        pki.save_private_key(private_key, p["privKey"])
        print("Created the private key", p["privKey"], "(keep it secret)")
    save_public_key(private_key, p["pubKey"])

    # 2. CSR signed with the private key
    csr = pki.build_csr(private_key, args.name, address=args.address, attributes=attributes,
                        process_instance=args.process_instance)

    # 3. TLS channel to the CA: the CA is verified, the requester stays anonymous (no certificate yet)
    if not os.path.exists(args.ca_cert):
        raise SystemExit(f"Missing the CA certificate {args.ca_cert}: the CA must be created first (ca.sh init)")
    context = tls_channel.client_context(args.ca_cert)
    try:
        with tls_channel.connect(args.ca_host, args.ca_port, "ca", context) as channel:
            print("Connected to the CA:", channel.version, channel.cipher)
            channel.send({"type": "certificate_request", "use": args.use, "csr": pki.to_pem(csr)})
            reply = channel.receive()
    except ssl.SSLError as error:
        raise SystemExit(f"The server at {args.ca_host}:{args.ca_port} is not the CA of {args.ca_cert}: {error}")
    except OSError as error:
        raise SystemExit(f"Cannot reach the CA at {args.ca_host}:{args.ca_port} ({error}): is the CA running (sh ca.sh serve)?")

    if reply.get("status") != "issued":
        raise SystemExit(f"The CA rejected the request: {reply.get('reason')}")

    # 4. Check what was received before saving it
    certificate = pki.certificate_from_pem(reply["certificate"])
    if not pki.is_issued_by(certificate, pki.load_certificate(args.ca_cert)):
        raise SystemExit("The received certificate was not issued by the CA")
    if not pki.has_public_key_of(certificate, private_key):
        raise SystemExit("The received certificate does not contain my public key")

    pki.save_pem(certificate, p["cert"])
    print("Saved", p["cert"], pki.read_certificate(certificate))
