"""
Generic TLS channel, client side and server side, used by the CA, the authorities and the readers.

  protocol:        TLS 1.3, or TLS 1.2 if the other side does not support 1.3 (never older)
  key exchange:    ECDHE on curve P-256 (fresh ephemeral keys for every connection)
  authentication:  elliptic-curve certificates with ECDSA signatures, issued by the CA
  encryption:      AES-GCM

TCP carries a stream of bytes with no message boundaries, so every message is a Python dict
sent as JSON and preceded by its length (4 bytes, big-endian).

Only Python's `ssl` module (OpenSSL) and `cryptography` are used.

Typical use:
  server:  tls_channel.serve(host, port, tls_channel.server_context(...), handler)
           handler(channel, peer) is called for every client that completes the handshake
  client:  with tls_channel.connect(host, port, server_name, tls_channel.client_context(...)) as channel:
               channel.send({...})
               reply = channel.receive()
"""
import json
import socket
import ssl
import struct
import threading

from cryptography import x509

import pki

MAX_MESSAGE_SIZE = 10 * 1024 * 1024    # 10 MB
HANDSHAKE_TIMEOUT = 10                 # seconds

# TLS 1.2 only: ECDHE key exchange, ECDSA authentication, AES-GCM encryption.
# (In TLS 1.3 the key exchange is always (EC)DHE and the signature type follows the certificate key.)
TLS12_CIPHERS = "ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-ECDSA-AES128-GCM-SHA256"


def _configure(context):
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers(TLS12_CIPHERS)
    context.set_ecdh_curve("prime256v1")   # ECDHE on P-256 only, for both TLS 1.2 and 1.3


def server_context(certificate, private_key, client_ca=None):
    """
    TLS context for a server.
      certificate, private_key:  the server's identity (certificate issued by the CA, and its key)
      client_ca:                 if given, clients MUST present a certificate issued by this CA (mutual TLS);
                                 if None, clients stay anonymous (the CA needs this: whoever asks for
                                 their first certificate does not have one yet)
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    _configure(context)
    context.load_cert_chain(certfile=certificate, keyfile=private_key)
    if client_ca:
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cafile=client_ca)
    return context


def client_context(ca, certificate=None, private_key=None):
    """
    TLS context for a client.
      ca:                        the CA certificate: only servers certified by this CA are accepted
      certificate, private_key:  if given, the client authenticates with this certificate
    The server name check is on; the expected name is passed to connect().
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)   # checks the server certificate AND its name
    _configure(context)
    context.load_verify_locations(cafile=ca)
    if certificate:
        context.load_cert_chain(certfile=certificate, keyfile=private_key)
    return context


class Channel:
    """
    An established and verified TLS connection.

      version, cipher     negotiated protocol and cipher suite (e.g. TLSv1.3, TLS_AES_256_GCM_SHA384)
      peer_certificate    the other side's certificate (x509), or None for an anonymous client
      peer_name           name in the other side's certificate
      peer_address        blockchain address in the other side's certificate, if any
      peer_attributes     list of attributes in the other side's certificate
      peer_process_instance  process instance id in the other side's certificate, if any
    """

    def __init__(self, tls_socket):
        self._socket = tls_socket
        self.cipher, self.version, _ = tls_socket.cipher()
        if "GCM" not in self.cipher:
            tls_socket.close()
            raise ssl.SSLError(f"cipher {self.cipher} is not AES-GCM")

        der = tls_socket.getpeercert(binary_form=True)
        self.peer_certificate = x509.load_der_x509_certificate(der) if der else None
        info = pki.read_certificate(self.peer_certificate) if self.peer_certificate else {}
        self.peer_name = info.get("name")
        self.peer_address = info.get("address")
        self.peer_attributes = info.get("attributes", [])
        self.peer_process_instance = info.get("process_instance")

    def send(self, message):
        """Send a dict."""
        data = json.dumps(message).encode("utf-8")
        self._socket.sendall(struct.pack(">I", len(data)) + data)

    def receive(self):
        """Receive a dict (waits until the whole message has arrived)."""
        (length,) = struct.unpack(">I", self._receive_exactly(4))
        if length > MAX_MESSAGE_SIZE:
            raise ValueError(f"message too large: {length} bytes")
        return json.loads(self._receive_exactly(length).decode("utf-8"))

    def _receive_exactly(self, size):
        data = b""
        while len(data) < size:
            chunk = self._socket.recv(size - len(data))
            if not chunk:
                raise ConnectionError("connection closed by the other side")
            data += chunk
        return data

    def close(self):
        self._socket.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def connect(host, port, server_name, context):
    """
    Open the TCP connection, run the TLS handshake and return a Channel.
    server_name is the name that MUST appear in the server's certificate (e.g. "ca", "authority1"),
    whatever IP address you connect to.
    """
    raw = socket.create_connection((host, port), timeout=HANDSHAKE_TIMEOUT)
    try:
        tls_socket = context.wrap_socket(raw, server_hostname=server_name)
        tls_socket.settimeout(None)
        return Channel(tls_socket)
    except Exception:
        raw.close()
        raise


def serve(host, port, context, handler, ready=None):
    """
    Listen forever. For every client: TLS handshake in its own thread, then handler(channel, peer).
    A rejected client or an error in the handler never stops the server.
    `ready`, if given, is a threading.Event set once the server is listening (useful in tests).
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # avoids "Address already in use" on restart
        listener.bind((host, port))
        listener.listen()
        print(f"[LISTENING] {host}:{port}", flush=True)
        if ready:
            ready.set()
        while True:
            raw, peer = listener.accept()
            threading.Thread(target=_serve_client, args=(context, raw, peer, handler), daemon=True).start()


def _serve_client(context, raw, peer, handler):
    raw.settimeout(HANDSHAKE_TIMEOUT)
    try:
        tls_socket = context.wrap_socket(raw, server_side=True)
        tls_socket.settimeout(None)
        channel = Channel(tls_socket)
    except (ssl.SSLError, OSError, ValueError) as error:
        print(f"[REJECTED] {peer}: {error}", flush=True)
        raw.close()
        return
    with channel:
        try:
            handler(channel, peer)
        except Exception as error:
            print(f"[ERROR] {peer}: {error}", flush=True)
