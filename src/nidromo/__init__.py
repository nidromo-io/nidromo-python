"""Python client for the Nidromo sports data API.

    from nidromo import Nidromo

    api = Nidromo()  # or Nidromo(api_key=...)
    print(api.list_sports()["data"])
"""
from . import types
from ._api import API_VERSION, Nidromo
from ._client import DEFAULT_BASE_URL, VERSION, NidromoClient, NidromoError, RateLimit, read_rate_limit

__version__ = VERSION
__all__ = [
    "API_VERSION",
    "DEFAULT_BASE_URL",
    "VERSION",
    "Nidromo",
    "NidromoClient",
    "NidromoError",
    "RateLimit",
    "read_rate_limit",
    "types",
]
