"""
Authority server: gives each reader its part of the MA-ABE decryption key, over mutual TLS.

  python3 ../src/authorities/authority_server.py -a 1        (from sh_files/, like the other scripts)

Who the reader is, and what it has, comes from the TLS handshake: the reader must present a certificate
(attCert) issued by the CA and prove it holds its private key. From that certificate the authority takes:
  - the address: the GID the key is generated for
  - the process instance id: the authority creates <process id>@AUTHn itself, only for that process instance
  - the attributes: only those of this authority (AUTH1 keeps e.g. MANUFACTURER@AUTH1)

Files used by authority N (its name is AUTHORITYN_NAME in .env, lowercased: AUTH1 -> auth1):
  src/authorities/auth1/cert/auth1_cert.crt          certificate of this authority (request_certificate.py --use server)
  src/authorities/auth1/privKey/auth1_privKey.key    its private key
  src/certification_authority/init/cert/ca_cert.crt  the CA certificate: only readers certified by this CA are accepted

Authority N listens on port 5060 + N - 1, as before.
Run it from sh_files/ or src/: the SQLite databases are opened as ../databases/...
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))    # src/authorities
SRC = os.path.dirname(HERE)                          # src
sys.path.insert(0, os.path.join(SRC, "utils"))       # tls_channel.py and pki.py
sys.path.insert(0, SRC)                              # block_int, maabe_class and the authorities package

import tls_channel                                                         # noqa: E402
import authorities.authority_key_generation as authority_key_generation  # noqa: E402
from authorities.authorities_info import authorities_names               # noqa: E402

DEFAULT_CA_CERT = os.path.join(SRC, "certification_authority", "init", "cert", "ca_cert.crt")
BASE_PORT = 5060


def make_handler(authority_number):
    """The function called for every reader that completes the TLS handshake."""

    def handle(channel, peer):
        # Here the reader has already proven, in the handshake, that it owns a certificate issued by the CA
        reader_address = channel.peer_address
        print(f"[CONNECTED] {peer} {channel.version} {channel.cipher} "
              f"name={channel.peer_name} address={reader_address}", flush=True)

        def reject(reason):
            channel.send({"status": "rejected", "reason": reason})
            print(f"[REJECTED] {peer} {channel.peer_name}: {reason}", flush=True)

        if not reader_address:
            return reject("the certificate contains no address")

        request = channel.receive()
        if request.get("type") != "key_request":
            return reject("unknown message type")

        # TLS proves WHO the reader is, not WHAT it asks for: the request must be about the certified address
        if str(request.get("address", "")).lower() != reader_address.lower():
            return reject("the requested address is not the one in the certificate")

        # The key is only for the process instance written in the certificate
        process_instance_id = channel.peer_process_instance
        if not process_instance_id:
            return reject("the certificate contains no process instance id")
        if str(request.get("process_instance_id")) != process_instance_id:
            return reject(f"the certificate is for process instance {process_instance_id}, "
                          f"not {request.get('process_instance_id')}")

        # <process id>@AUTHn plus this authority's attributes among those certified by the CA
        attributes = authority_key_generation.attributes_of_authority(authority_number, channel.peer_attributes,
                                                                      process_instance_id)

        try:
            # GID, process instance and attributes all come from the certificate, never from the request
            key = authority_key_generation.generate_user_key(authority_number, reader_address,
                                                             process_instance_id, channel.peer_attributes)
        except IndexError:
            # Nothing in this authority's database for that process instance: authority.py has not run for it
            return reject(f"this authority has no keys for process instance {process_instance_id} "
                          f"(its setup has not run for it: restart it with sh authorities.sh)")
        except Exception as error:
            print(f"[ERROR] {peer} key generation failed: {error!r}", flush=True)
            return reject("key generation failed")

        channel.send({"status": "ok", "key": key.decode("utf-8")})
        print(f"[KEY SENT] {peer} address={reader_address} process_instance={process_instance_id} "
              f"attributes={attributes}", flush=True)

    return handle


if __name__ == "__main__":
    names = authorities_names()
    parser = argparse.ArgumentParser(description="Authority server")
    parser.add_argument("-a", "--authority", type=int, required=True,
                        help="authority number (1 = AUTHORITY1_NAME in .env)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, help="default: 5060 + authority number - 1")
    parser.add_argument("--ca-cert", default=DEFAULT_CA_CERT, help="the CA certificate (trust anchor)")
    args = parser.parse_args()

    if not 1 <= args.authority <= len(names):
        raise SystemExit(f"Invalid authority number: .env defines {len(names)} authorities")

    # AUTH1 -> auth1: the name in the authority's certificate and the name of its folder
    name = names[args.authority - 1].lower()
    certificate = os.path.join(HERE, name, "cert", f"{name}_cert.crt")
    private_key = os.path.join(HERE, name, "privKey", f"{name}_privKey.key")
    for path in (certificate, private_key, args.ca_cert):
        if not os.path.exists(path):
            raise SystemExit(f"Missing {path} (request the certificates with sh certificates.sh)")

    port = args.port or BASE_PORT + args.authority - 1
    print(f"[STARTING] {name}, authority {args.authority}", flush=True)

    # Mutual TLS: readers must present a certificate issued by the CA
    context = tls_channel.server_context(certificate, private_key, client_ca=args.ca_cert)
    try:
        tls_channel.serve(args.host, port, context, make_handler(args.authority))
    except OSError as error:
        raise SystemExit(f"❌ {name} cannot listen on {args.host}:{port}: {error}")
