"""Map a published INF back to its driver store package, and size it.

Windows renames every third party INF to oem<n>.inf when it publishes it, so
the only way to get from a binding decision to bytes on disk is the driver
database, which records the package directory for each published name.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

DRIVER_DB_KEY = r"SYSTEM\DriverDatabase\DriverInfFiles"
SYSTEM_ROOT = os.environ.get("SystemRoot", r"C:\Windows")
FILE_REPOSITORY = os.path.join(SYSTEM_ROOT, "System32", "DriverStore", "FileRepository")


def published_to_package() -> Dict[str, str]:
    """{published inf name: driver store package directory name}."""
    import winreg

    mapping: Dict[str, str] = {}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DRIVER_DB_KEY) as root:
        index = 0
        while True:
            try:
                name = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(root, name) as sub:
                    value, _ = winreg.QueryValueEx(sub, "Active")
            except OSError:
                continue
            if value:
                mapping[name.lower()] = str(value).lower()
    return mapping


def directory_size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


def package_sizes(repository: str = FILE_REPOSITORY) -> Dict[str, int]:
    """{package directory name: bytes on disk} for the whole repository."""
    sizes: Dict[str, int] = {}
    if not os.path.isdir(repository):
        return sizes
    for name in os.listdir(repository):
        full = os.path.join(repository, name)
        if os.path.isdir(full):
            sizes[name.lower()] = directory_size(full)
    return sizes


@dataclass
class DriverStore:
    """Published INF names joined to package directories and their sizes."""

    packages: Dict[str, str] = field(default_factory=dict)
    sizes: Dict[str, int] = field(default_factory=dict)

    @classmethod
    def live(cls, repository: str = FILE_REPOSITORY) -> "DriverStore":
        return cls(packages=published_to_package(), sizes=package_sizes(repository))

    def to_dict(self) -> dict:
        return {"packages": self.packages, "sizes": self.sizes}

    @classmethod
    def from_dict(cls, data: dict) -> "DriverStore":
        return cls(packages=dict(data.get("packages", {})), sizes=dict(data.get("sizes", {})))

    def package_for(self, inf: str) -> Optional[str]:
        """Package directory for a published INF, falling back to its stem."""
        inf = inf.lower()
        direct = self.packages.get(inf)
        if direct:
            return direct
        stem = inf + "_"
        for name in self.sizes:
            if name.startswith(stem):
                return name
        return None

    def size_of(self, inf: str) -> int:
        package = self.package_for(inf)
        return self.sizes.get(package, 0) if package else 0

    def total_size(self, infs: Optional[Iterable[str]] = None) -> int:
        if infs is None:
            return sum(self.sizes.values())
        seen: List[str] = []
        total = 0
        for inf in infs:
            package = self.package_for(inf)
            if package and package not in seen:
                seen.append(package)
                total += self.sizes.get(package, 0)
        return total
