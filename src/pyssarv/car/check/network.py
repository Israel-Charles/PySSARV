"""Why the LiDAR cannot be reached, and what to do about it."""

from __future__ import annotations

import ipaddress
import re
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

_INTERFACES = Path("/sys/class/net")


@dataclass(frozen=True)
class Network:
    """How this computer would reach the LiDAR."""

    system: str  # linux, darwin or win32
    lidar: str
    own: str = ""  # this computer's address on the way there
    through: str = ""  # the interface, where known
    wired: dict[str, bool] = field(default_factory=dict)  # and whether something is plugged in
    wireless: frozenset[str] = frozenset()
    has_nmcli: bool = True

    @property
    def beside(self) -> bool:
        """Whether this computer has an address next to the LiDAR's."""
        if not self.own:
            return False
        near = ipaddress.ip_network(f"{self.lidar}/24", strict=False)
        return ipaddress.ip_address(self.own) in near


def look(lidar: str) -> Network:
    """Find out how things are. Nothing is sent."""
    own = ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as way:
            way.connect((lidar, 9))  # only looks up which way it would go
            own = way.getsockname()[0]
    except OSError:
        pass
    if sys.platform != "linux":
        return Network(sys.platform, lidar, own)
    wired, wireless = {}, set()
    for one in _INTERFACES.iterdir():
        if (one / "wireless").exists():
            wireless.add(one.name)
        elif (one / "device").exists() and _text(one / "type") == "1":
            wired[one.name] = _text(one / "carrier") == "1"
    return Network(
        "linux", lidar, own, _interface_of(own), wired, frozenset(wireless),
        shutil.which("nmcli") is not None,
    )  # fmt: skip


def advice(network: Network) -> tuple[str, tuple[str, ...]]:
    """What is wrong, and what to do."""
    n = network
    if n.system == "linux" and n.wired and not any(n.wired.values()):
        return "nothing is plugged into the network port, or it has no power", (
            "The LiDAR needs 10 to 30 V, and up to 10 s to start.",
        )
    if n.beside and n.through in n.wireless:
        return f"the computer looks for the LiDAR on {n.through}, which is wireless", (
            f"Both networks use addresses like {n.lidar}. Send only this one through the cable:",
            *_add_address(n, alone=True),
        )
    if n.beside:
        return "the computer is on the right network, but the LiDAR does not answer", (
            "The LiDAR needs 10 to 30 V, and up to 10 s to start. Its blue light stops blinking.",
            "It talks to one program at a time: is another one using it?",
            "If its address was changed, set it in config/hokuyo.toml.",
        )
    return f"this computer has no address beside the LiDAR's, {n.lidar}", _add_address(n)


def _add_address(n: Network, alone: bool = False) -> tuple[str, ...]:
    ours = _neighbor(n.lidar)
    if n.system == "darwin":
        return (
            "networksetup -listallnetworkservices",
            f'sudo networksetup -setmanual "NAME OF THE WIRED ONE" {ours} 255.255.255.0',
            "Or, to keep the address it has, add one until the next restart. The name, such as en6,"
            " is in networksetup -listallhardwareports:",
            f"sudo ifconfig en6 alias {ours} 255.255.255.0",
        )
    if n.system == "win32":
        return (
            "In PowerShell, as administrator:",
            "Get-NetAdapter",
            f'New-NetIPAddress -InterfaceAlias "NAME OF THE WIRED ONE" -IPAddress {ours}'
            " -PrefixLength 24",
        )
    port = next((name for name, plugged in sorted(n.wired.items()) if plugged), "eth0")
    size, route = ("32", f' ipv4.routes "{n.lidar}/32"') if alone else ("24", "")
    if n.has_nmcli:
        return (
            f"sudo nmcli connection add type ethernet ifname {port} con-name lidar"
            f" ipv4.method manual ipv4.addresses {ours}/{size}{route}"
            " ipv4.never-default yes ipv6.method ignore",
            "sudo nmcli connection up lidar",
        )
    lines = [f"sudo ip address add {ours}/{size} dev {port}"]
    if alone:
        lines.append(f"sudo ip route add {n.lidar}/32 dev {port}")
    return (*lines, "This lasts until the next restart. docs/car.md has the way to keep it.")


def _neighbor(lidar: str) -> str:
    """An address next to the LiDAR's."""
    first, _, last = lidar.rpartition(".")
    return f"{first}.{15 if last != '15' else 16}"


def _interface_of(own: str) -> str:
    if not own:
        return ""
    try:
        listed = subprocess.run(
            ["ip", "-o", "-4", "address"], capture_output=True, text=True, timeout=2, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    found = re.search(rf"^\d+: (\S+)\s+inet {re.escape(own)}/", listed, re.MULTILINE)
    return found[1] if found else ""


def _text(file: Path) -> str:
    try:
        return file.read_text().strip()
    except OSError:  # a switched off port has no carrier to read
        return ""
