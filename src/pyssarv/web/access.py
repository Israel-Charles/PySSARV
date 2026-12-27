"""Who may open the page, and who may drive.

On this computer alone, no key is needed. When the page is shared on the network, every visitor
needs one of two keys: one to watch, and one to control the car. Each car has its own.
"""

from __future__ import annotations

import os
import secrets
import socket
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pyssarv.core import ConfigError

Role = Literal["watch", "control"]

_SHORTEST_KEY = 4
_LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}


@dataclass(frozen=True)
class Keys:
    watch: str
    control: str


@dataclass(frozen=True)
class Access:
    """The rules for this run. Without `keys`, only this computer can connect."""

    keys: Keys | None = None

    def role(self, key: str) -> Role | None:
        """What a visitor with this key may do, or `None` to refuse them."""
        if self.keys is None:
            return "control"
        given = key.encode()
        if secrets.compare_digest(given, self.keys.control.encode()):
            return "control"
        if secrets.compare_digest(given, self.keys.watch.encode()):
            return "watch"
        return None

    def allows(self, host: str, origin: str | None) -> bool:
        """Whether a request comes from our own page.

        Any website open in the browser can try to connect here, so its address must match ours.
        """
        if origin is not None and urlsplit(origin).netloc != host:
            return False
        return self.keys is not None or urlsplit(f"//{host}").hostname in _LOCAL_NAMES


def load_keys(folder: Path) -> Keys:
    """The keys of this car, made on first use and kept in the config folder."""
    path = folder / "keys.toml"
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8"))
        keys = Keys(values["watch"], values["control"])
    except FileNotFoundError:
        keys = Keys(secrets.token_urlsafe(16), secrets.token_urlsafe(16))
        folder.mkdir(parents=True, exist_ok=True)
        text = (
            "# Anyone with these can open this car's page. Delete the file to get new ones,\n"
            f"# or write your own, with {_SHORTEST_KEY} characters or more.\n"
            f'watch = "{keys.watch}"\ncontrol = "{keys.control}"\n'
        )
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(text)
        return keys
    except (KeyError, tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path}: {error}. Delete it to get new keys") from None
    for key in (keys.watch, keys.control):
        if not isinstance(key, str) or len(key) < _SHORTEST_KEY:
            raise ConfigError(f"{path}: keys need quotes, and {_SHORTEST_KEY} characters or more")
    if keys.watch == keys.control:
        raise ConfigError(f"{path}: the two keys must differ")
    return keys


def network_address() -> str:
    """This computer's address on the local network."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # picks a network interface, and sends nothing
            return probe.getsockname()[0]
        except OSError:
            return socket.gethostname()
