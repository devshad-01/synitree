"""Version and build metadata, reported by `synitree version` and the API."""

import os
import platform
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version


@dataclass(frozen=True, slots=True)
class BuildInfo:
    version: str
    commit: str
    python: str


def build_info() -> BuildInfo:
    try:
        pkg_version = version("synitree")
    except PackageNotFoundError:
        pkg_version = "0.0.0+unknown"
    return BuildInfo(
        version=pkg_version,
        commit=os.environ.get("SYNITREE_BUILD_COMMIT", "dev"),
        python=platform.python_version(),
    )
