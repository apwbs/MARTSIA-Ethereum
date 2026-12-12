"""
Reader side: asks an authority for its part of the MA-ABE decryption key, over mutual TLS,
and stores it in the reader's database (read later by reader.py).

  python3 ../src/utils/client.py -r MANUFACTURER -a 1        (from sh_files/, as decrypt.sh does)

The reader authenticates with the certificate issued by the CA, in src/users/<name>/
(request_certificate.py --name manufacturer --use client --address <MANUFACTURER_ADDRESS>
 --attributes MANUFACTURER@AUTH1 --process-instance <PROCESS_INSTANCE_ID>).
The address in that certificate must be exactly <NAME>_ADDRESS in .env: the keys are generated for that GID.
Its process instance id must be PROCESS_INSTANCE_ID in .env: the authorities give keys only for that one.

Authority N is reached on SERVER_ADDRESS (from .env), port 5060 + N - 1, and must present a certificate
issued by the CA with its name (AUTHORITYN_NAME in .env, lowercased: AUTH1 -> auth1).
"""
import argparse
import os
import sqlite3
import ssl
import sys

HERE = os.path.dirname(os.path.abspath(__file__))    # src/utils: tls_channel.py and pki.py
SRC = os.path.dirname(HERE)                          # src
sys.path.insert(0, HERE)
sys.path.insert(0, SRC)                              # the authorities package

import pki                                            # noqa: E402
import tls_channel                                    # noqa: E402
from authorities.authorities_info import authorities_names  # noqa: E402
from utils.settings import config                           # noqa: E402

DEFAULT_CA_CERT = os.path.join(SRC, "certification_authority", "init", "cert", "ca_cert.crt")
USERS_DIR = os.path.join(SRC, "users")
BASE_PORT = 5060


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ask an authority for its part of the decryption key")
    parser.add_argument("-r", "--requester_name", required=True, help="reader name in .env, e.g. MANUFACTURER")
    parser.add_argument("-a", "--authority", type=int, required=True, help="authority number")
    parser.add_argument("--host", default=None, help="default: SERVER_ADDRESS in .env")
    parser.add_argument("--port", type=int, help="default: 5060 + authority number - 1")
    parser.add_argument("--ca-cert", default=DEFAULT_CA_CERT, help="the CA certificate (trust anchor)")
    args = parser.parse_args()

    names = authorities_names()
    if not 1 <= args.authority <= len(names):
        raise SystemExit(f"Invalid authority number: .env defines {len(names)} authorities")

    process_instance_id = str(int(config("PROCESS_INSTANCE_ID")))
    reader_address = config(args.requester_name + "_ADDRESS")
    authority = "Auth-" + str(args.authority)          # how reader.py looks the key up in reader.db
    server_name = names[args.authority - 1].lower()    # AUTH1 -> auth1: the name in the authority's certificate

    connection = sqlite3.connect("../databases/reader/reader.db")
    x = connection.cursor()

    # Nothing to do if this authority already gave its key for this process instance
    x.execute("SELECT * FROM authorities_generated_decription_keys "
              "WHERE process_instance=? AND authority_name=? AND reader_address=?",
              (process_instance_id, authority, reader_address))
    if x.fetchall():
        print(f"✅ Key already present for {authority}!")
        sys.exit(0)

    # The reader's certificate and private key, from request_certificate.py
    name = args.requester_name.lower()
    certificate = os.path.join(USERS_DIR, name, "cert", f"{name}_cert.crt")
    private_key = os.path.join(USERS_DIR, name, "privKey", f"{name}_privKey.key")
    for path in (certificate, private_key, args.ca_cert):
        if not os.path.exists(path):
            raise SystemExit(f"Missing {path}")

    # The authority generates the key for the address in the certificate: it must be the one in .env,
    # character by character, because reader.py decrypts with the .env address as GID
    certified = pki.read_certificate(pki.load_certificate(certificate))
    if certified["address"] != reader_address:
        raise SystemExit(f"The address in {certificate} ({certified['address']}) is not "
                         f"{args.requester_name}_ADDRESS in .env ({reader_address})")
    # The authorities give keys only for the process instance written in the certificate
    if certified["process_instance"] != process_instance_id:
        raise SystemExit(f"{certificate} is for process instance {certified['process_instance']}, "
                         f"but PROCESS_INSTANCE_ID in .env is {process_instance_id}: request a new certificate")

    host = args.host or config("SERVER_ADDRESS")
    port = args.port or BASE_PORT + args.authority - 1

    # Mutual TLS: the reader checks that it is talking to the right authority, and presents its certificate
    context = tls_channel.client_context(args.ca_cert, certificate, private_key)
    try:
        with tls_channel.connect(host, port, server_name, context) as channel:
            channel.send({"type": "key_request", "process_instance_id": process_instance_id,
                          "address": reader_address})
            reply = channel.receive()
    except ssl.SSLError as error:
        raise SystemExit(f"❌ TLS with {authority} ({server_name}) at {host}:{port} failed: {error}")
    except OSError as error:
        raise SystemExit(f"❌ Cannot reach {authority} ({server_name}) at {host}:{port} ({error}): "
                         f"are the Authorities running (sh authorities.sh)?")

    if reply.get("status") != "ok":
        raise SystemExit(f"❌ {authority} rejected the request: {reply.get('reason')}")

    x.execute("INSERT OR IGNORE INTO authorities_generated_decription_keys VALUES (?,?,?,?)",
              (process_instance_id, reader_address, authority, reply["key"]))
    connection.commit()
    print(f"✅ Key generation completed for {authority} and requester {args.requester_name}!")
