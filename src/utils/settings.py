"""
Where MARTSIA reads its settings (addresses, keys, process instance, network...).

  MARTSIA_ENV not set       src/.env, the file of the Wiki (Ganache)
  MARTSIA_ENV=<file>        that file, e.g. src/.env.tests for the tests on the public testnets

Environment variables win over the file: NETWORK=sepolia sh deployment.sh uses Sepolia
whatever the file says.
"""
import os

from decouple import Config, RepositoryEnv

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_FILE = os.path.abspath(os.environ.get("MARTSIA_ENV") or os.path.join(SRC, ".env"))

if not os.path.exists(ENV_FILE):
    raise FileNotFoundError(f"Settings file not found: {ENV_FILE}")

config = Config(RepositoryEnv(ENV_FILE))
