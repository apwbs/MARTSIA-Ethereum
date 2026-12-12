"""
Keys, certificate signing requests (CSRs) and certificates for the MARTSIA PKI.

Built on two maintained libraries:
  cryptography  keys, CSRs, certificates and signatures
  pyasn1        DER encoding of the two custom extensions

Every key is an elliptic-curve key on P-256 and every signature is ECDSA with SHA-256.

Custom extensions use the same OIDs and encoding as SPARTA (src/certauth/ca.go),
so certificates can be read by that Go code too:
  1.2.3.4.5.6.7.8.1  blockchain address   ASN.1 UTF8String
  1.2.3.4.5.6.7.8.2  attributes           ASN.1 SEQUENCE OF UTF8String
  1.2.3.4.5.6.7.8.3  process instance id  ASN.1 UTF8String (digits only)
"""
import datetime
import os

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pyasn1.codec.der import decoder as der_decoder
from pyasn1.codec.der import encoder as der_encoder
from pyasn1.type import char, univ

ADDRESS_OID = x509.ObjectIdentifier("1.2.3.4.5.6.7.8.1")
ATTRIBUTES_OID = x509.ObjectIdentifier("1.2.3.4.5.6.7.8.2")
PROCESS_INSTANCE_OID = x509.ObjectIdentifier("1.2.3.4.5.6.7.8.3")

CURVE = ec.SECP256R1()      # P-256
HASH = hashes.SHA256()      # signatures are ECDSA-SHA256

_STRING_TYPES = (char.UTF8String, char.PrintableString, char.IA5String)


# -----------------------------------------------------------------------------
# Private keys
# -----------------------------------------------------------------------------

def new_private_key():
    """A new private key on curve P-256."""
    return ec.generate_private_key(CURVE)


def save_private_key(key, path):
    """Write the private key as PEM, readable only by the file's owner (mode 600)."""
    data = key.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as f:
        f.write(data)


def load_private_key(path):
    with open(path, "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


# -----------------------------------------------------------------------------
# PEM files and strings
# -----------------------------------------------------------------------------

def to_pem(certificate_or_csr):
    return certificate_or_csr.public_bytes(serialization.Encoding.PEM).decode("ascii")


def save_pem(certificate_or_csr, path):
    with open(path, "w") as f:
        f.write(to_pem(certificate_or_csr))


def load_certificate(path):
    with open(path, "rb") as f:
        return x509.load_pem_x509_certificate(f.read())


def certificate_from_pem(text):
    return x509.load_pem_x509_certificate(text.encode("ascii"))


def csr_from_pem(text):
    return x509.load_pem_x509_csr(text.encode("ascii"))


# -----------------------------------------------------------------------------
# Custom extensions (DER encoding with pyasn1)
# -----------------------------------------------------------------------------

class _StringList(univ.SequenceOf):
    componentType = char.UTF8String()


def _decode_der(data):
    value, rest = der_decoder.decode(data)
    if rest:
        raise ValueError("unexpected bytes after the DER value")
    return value


def encode_address(address):
    return der_encoder.encode(char.UTF8String(address))


def decode_address(data):
    value = _decode_der(data)
    if not isinstance(value, _STRING_TYPES):
        raise ValueError("the address extension is not an ASN.1 string")
    return str(value)


def encode_process_instance(process_instance):
    process_instance = str(process_instance)
    if not process_instance.isdigit():
        raise ValueError("the process instance id must contain only digits")
    return der_encoder.encode(char.UTF8String(process_instance))


def decode_process_instance(data):
    value = decode_address(data)    # same encoding as the address: one ASN.1 string
    if not value.isdigit():
        raise ValueError("the process instance id extension does not contain only digits")
    return value


def encode_attributes(attributes):
    values = _StringList()
    values.extend(char.UTF8String(a) for a in attributes)
    return der_encoder.encode(values)


def decode_attributes(data):
    value = _decode_der(data)
    if not isinstance(value, (univ.SequenceOf, univ.Sequence)):
        raise ValueError("the attributes extension is not an ASN.1 SEQUENCE")
    attributes = []
    for item in value:
        if not isinstance(item, _STRING_TYPES):
            raise ValueError("an attribute is not an ASN.1 string")
        attributes.append(str(item))
    return attributes


def _data_extensions(address, attributes, process_instance=None):
    """Extensions carrying address, attributes and process instance id.
    Never critical: no standard software knows these OIDs."""
    extensions = []
    if address:
        extensions.append(x509.UnrecognizedExtension(ADDRESS_OID, encode_address(address)))
    if attributes:
        extensions.append(x509.UnrecognizedExtension(ATTRIBUTES_OID, encode_attributes(attributes)))
    if process_instance:
        extensions.append(x509.UnrecognizedExtension(PROCESS_INSTANCE_OID, encode_process_instance(process_instance)))
    return extensions


def _read_data_extensions(extensions):
    """(address, attributes, process_instance) from the extensions of a certificate or a CSR."""
    address, attributes, process_instance = None, [], None
    for extension in extensions:
        if extension.oid == ADDRESS_OID:
            address = decode_address(extension.value.value)
        elif extension.oid == ATTRIBUTES_OID:
            attributes = decode_attributes(extension.value.value)
        elif extension.oid == PROCESS_INSTANCE_OID:
            process_instance = decode_process_instance(extension.value.value)
    return address, attributes, process_instance


def _common_name(name):
    values = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return values[0].value if values else None


# -----------------------------------------------------------------------------
# Certificate signing requests
# -----------------------------------------------------------------------------

def build_csr(private_key, name, address=None, attributes=(), process_instance=None):
    """CSR asking for `name`, `address`, `attributes` and `process_instance`, signed with the requester's private key."""
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
    for extension in _data_extensions(address, list(attributes), process_instance):
        builder = builder.add_extension(extension, critical=False)
    return builder.sign(private_key, HASH)


def read_csr(csr):
    """{'name', 'address', 'attributes', 'process_instance'} requested in the CSR."""
    address, attributes, process_instance = _read_data_extensions(csr.extensions)
    return {"name": _common_name(csr.subject), "address": address, "attributes": attributes,
            "process_instance": process_instance}


# -----------------------------------------------------------------------------
# Certificates
# -----------------------------------------------------------------------------

def _key_usage(digital_signature=False, certificate_signing=False):
    return x509.KeyUsage(
        digital_signature=digital_signature, content_commitment=False, key_encipherment=False,
        data_encipherment=False, key_agreement=False, key_cert_sign=certificate_signing,
        crl_sign=certificate_signing, encipher_only=False, decipher_only=False,
    )


def issue_certificate(name, public_key, use, ca_private_key, ca_certificate=None,
                      address=None, attributes=(), process_instance=None, days=365):
    """
    A certificate signed by the CA with ECDSA-SHA256.

    use = "ca"      self-signed root certificate (ca_certificate must be None)
          "server"  TLS server; `name` goes into the SubjectAlternativeName, which is what clients check
          "client"  TLS client, e.g. a reader's certificate with its attributes
    """
    if use not in ("ca", "server", "client"):
        raise ValueError("use must be 'ca', 'server' or 'client'")

    now = datetime.datetime.now(datetime.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])

    if use == "ca":
        issuer = subject
        authority_key_id = x509.AuthorityKeyIdentifier.from_issuer_public_key(public_key)
    else:
        issuer = ca_certificate.subject
        ca_key_id = ca_certificate.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
        authority_key_id = x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_key_id)

    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())  # every certificate gets a different serial number
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
        .add_extension(authority_key_id, critical=False)
    )

    if use == "ca":
        builder = (builder
                   .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                   .add_extension(_key_usage(certificate_signing=True), critical=True))
    else:
        purpose = ExtendedKeyUsageOID.SERVER_AUTH if use == "server" else ExtendedKeyUsageOID.CLIENT_AUTH
        builder = (builder
                   .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                   .add_extension(_key_usage(digital_signature=True), critical=True)
                   .add_extension(x509.ExtendedKeyUsage([purpose]), critical=False))
        if use == "server":
            builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)

    for extension in _data_extensions(address, list(attributes), process_instance):
        builder = builder.add_extension(extension, critical=False)

    return builder.sign(ca_private_key, HASH)


def read_certificate(certificate):
    """{'name', 'address', 'attributes', 'process_instance'} contained in the certificate."""
    address, attributes, process_instance = _read_data_extensions(certificate.extensions)
    return {"name": _common_name(certificate.subject), "address": address, "attributes": attributes,
            "process_instance": process_instance}


def is_issued_by(certificate, ca_certificate):
    """True if `certificate` was issued and signed by the CA of `ca_certificate`."""
    try:
        certificate.verify_directly_issued_by(ca_certificate)
        return True
    except (ValueError, TypeError, InvalidSignature):
        return False


def has_public_key_of(certificate, private_key):
    """True if the certificate contains the public key that matches `private_key`."""
    encoding, fmt = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    return (certificate.public_key().public_bytes(encoding, fmt)
            == private_key.public_key().public_bytes(encoding, fmt))
