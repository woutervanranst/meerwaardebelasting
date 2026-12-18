from ..models import Account
from . import bux, degiro, ibkr, saxo
from .base import NotNeeded, UnknownFile, open_upload

ADAPTERS = [bux, degiro, ibkr, saxo]


def read_file(name: str, content: bytes) -> list[Account]:
    upload = open_upload(name, content)
    for adapter in ADAPTERS:
        if adapter.matches(upload):
            return adapter.read(upload)
    raise UnknownFile(f"{name}: dit bestand herken ik niet. Kijk in de README welke export je nodig hebt.")


__all__ = ["ADAPTERS", "NotNeeded", "UnknownFile", "read_file"]
