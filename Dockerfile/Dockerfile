# syntax=docker/dockerfile:1
#
# MARTSIA-Demo (Ethereum) on Python 3.10 with Charm v0.63
#
#   Python 3.10  the newest Python that web3 v5 runs on (block_int.py uses web3.toHex, removed in web3 v6)
#   Charm v0.63  MA-ABE (MaabeRW15) with the same API as before; supports Python 3.8-3.14
#
# Build (from the folder that contains this file):
#   docker build -t martsia:py310 .
#
# The PBC and Charm steps follow the build that Charm's CI tested for v0.63 (PBC 1.0.0).

FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    LD_LIBRARY_PATH=/usr/local/lib \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_NO_CACHE_DIR=1

# 1. System packages: Python 3.10, build tools for PBC and Charm, sqlite3, utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-dev python3-pip \
        build-essential flex bison libfl-dev m4 libgmp-dev libssl-dev \
        git wget curl ca-certificates xz-utils sqlite3 nano \
    && rm -rf /var/lib/apt/lists/*

# 2. PBC 1.0.0, the pairing library used by Charm: same version and build steps as Charm v0.63's CI.
#    The size and SHA-256 of the download are printed in the build log, so a wrong file is easy to spot.
RUN cd /tmp \
    && wget -q https://crypto.stanford.edu/pbc/files/pbc-1.0.0.tar.gz \
    && ls -l pbc-1.0.0.tar.gz && sha256sum pbc-1.0.0.tar.gz \
    && tar xzf pbc-1.0.0.tar.gz \
    && cd pbc-1.0.0 \
    && ./configure LDFLAGS="-lgmp" \
    && make && make install && ldconfig \
    && cd / && rm -rf /tmp/pbc-1.0.0 /tmp/pbc-1.0.0.tar.gz

# 3. pip and setuptools 69: Charm needs setuptools >= 68, web3 v5 needs pkg_resources (dropped by later setuptools)
RUN python3 -m pip install --upgrade pip "setuptools>=68,<70" wheel

# 4. Charm from the v0.63 release tag (not the master branch, whose RW15 changes the ciphertext format)
RUN git clone --depth 1 --branch v0.63 https://github.com/JHUISI/charm.git /tmp/charm \
    && cd /tmp/charm \
    && python3 -m pip install "pyparsing>=3,<4" \
    && ./configure.sh --python=/usr/bin/python3 \
    && make && make install && ldconfig \
    && cd / && rm -rf /tmp/charm

# 5. MARTSIA's Python packages (these versions install and import on Python 3.10)
RUN python3 -m pip install \
        "web3==5.31.4" \
        "ipfshttpclient==0.8.0a2" \
        "urllib3<2" \
        "python-decouple==3.8" \
        "cryptography" \
        "pyasn1"

# 6. IPFS daemon go-ipfs 0.8.0 (ipfshttpclient 0.8.0a2 accepts daemons from 0.5.0 up to, not including, 0.9.0)
#    Tries the GitHub release first (fast), then the IPFS dist site, each with a time limit.
RUN ARCH="$(dpkg --print-architecture)" \
    && FILE="go-ipfs_v0.8.0_linux-${ARCH}.tar.gz" \
    && cd /tmp \
    && ( wget -q --tries=3 --timeout=60 -O "$FILE" "https://github.com/ipfs/kubo/releases/download/v0.8.0/${FILE}" \
      || wget -q --tries=3 --timeout=120 -O "$FILE" "https://dist.ipfs.tech/go-ipfs/v0.8.0/${FILE}" ) \
    && ls -l "$FILE" && sha256sum "$FILE" \
    && tar xzf "$FILE" \
    && cp go-ipfs/ipfs /usr/local/bin/ipfs \
    && rm -rf /tmp/go-ipfs* \
    && ipfs init

# 7. Node.js 18 and Truffle (deployment.sh runs `truffle migrate`)
RUN ARCH="$(dpkg --print-architecture)" \
    && case "$ARCH" in \
         amd64) NODE_ARCH=x64 ;; \
         arm64) NODE_ARCH=arm64 ;; \
         *) echo "Unsupported architecture: $ARCH" && exit 1 ;; \
       esac \
    && wget -q "https://nodejs.org/dist/v18.20.8/node-v18.20.8-linux-${NODE_ARCH}.tar.xz" -O /tmp/node.tar.xz \
    && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 \
    && rm /tmp/node.tar.xz \
    && npm install -g truffle@5.11.5

# 8. Checks: the build stops here if something does not work
RUN python3 - <<'EOF'
from charm.toolbox.pairinggroup import PairingGroup, GT
from charm.core.engine.util import objectToBytes, bytesToObject
from charm.schemes.abenc.abenc_maabe_rw15 import MaabeRW15, merge_dicts

group = PairingGroup('BN254')
maabe = MaabeRW15(group)
gp = maabe.setup()
pk1, sk1 = maabe.authsetup(gp, 'UT')
pk2, sk2 = maabe.authsetup(gp, 'OU')
keys1 = maabe.multiple_attributes_keygen(gp, sk1, 'bob', ['STUDENT@UT', 'PHD@UT'])
keys2 = maabe.multiple_attributes_keygen(gp, sk2, 'bob', ['STUDENT@OU'])
message = group.random(GT)
ct = maabe.encrypt(gp, {'UT': pk1, 'OU': pk2}, message,
                   '(STUDENT@UT or PROFESSOR@OU) and (STUDENT@UT or MASTERS@OU)')
assert maabe.decrypt(gp, {'GID': 'bob', 'keys': merge_dicts(keys1, keys2)}, ct) == message
assert bytesToObject(objectToBytes(message, group), group) == message
assert group.deserialize(group.serialize(message)) == message
print("Charm MA-ABE (RW15) OK")

from web3 import Web3
import ipfshttpclient, decouple, cryptography, pyasn1
assert hasattr(Web3, "toHex")
print("Python packages OK")
EOF
RUN python3 --version && ipfs version && node --version && truffle version

WORKDIR /
CMD ["/bin/bash"]
