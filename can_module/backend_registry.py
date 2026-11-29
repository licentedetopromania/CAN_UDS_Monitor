"""Central registry for python-can backends and their configuration."""

from __future__ import annotations

import importlib.util
import platform
import sys
from typing import Any

try:
    import can
except ImportError:
    can = None


# Conservative metadata: unknown capabilities are deliberately not guessed.
BACKEND_PROFILES = {
    "kvaser": {
        "dependency": "canlib",
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate", "fd", "data_bitrate"],
    },
    "vector": {
        "dependency": "vxlapi",
        "platforms": ["Windows"],
        "options": ["channel", "bitrate", "fd", "data_bitrate"],
    },
    "ixxat": {
        "dependency": "ixxat",
        "platforms": ["Windows", "Linux"],
        "options": ["channel", "bitrate", "fd", "data_bitrate"],
    },
    "pcan": {
        "dependency": None,
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate", "fd", "data_bitrate"],
    },
    "socketcan": {
        "dependency": None,
        "platforms": ["Linux"],
        "options": ["channel", "fd", "data_bitrate"],
    },
    "virtual": {
        "dependency": None,
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "receive_own_messages"],
    },
    "slcan": {
        "dependency": "serial",
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate", "ttyBaudrate"],
    },
    "serial": {
        "dependency": "serial",
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate"],
    },
    "gs_usb": {
        "dependency": None,
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate", "fd"],
    },
    "canalystii": {
        "dependency": None,
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate"],
    },
    "seeedstudio": {
        "dependency": None,
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate"],
    },
    "usb2can": {
        "dependency": None,
        "platforms": ["Windows", "Linux"],
        "options": ["channel", "bitrate"],
    },
    "systec": {
        "dependency": None,
        "platforms": ["Windows", "Linux"],
        "options": ["channel", "bitrate"],
    },
    "nican": {
        "dependency": None,
        "platforms": ["Windows"],
        "options": ["channel", "bitrate"],
    },
    "nixnet": {
        "dependency": "nixnet",
        "platforms": ["Windows", "Linux"],
        "options": ["channel", "bitrate", "fd"],
    },
    "neovi": {
        "dependency": "ics",
        "platforms": ["Windows"],
        "options": ["channel", "bitrate"],
    },
    "cantact": {
        "dependency": "cantact",
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate"],
    },
    "robotell": {
        "dependency": None,
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel", "bitrate"],
    },
    "udp_multicast": {
        "dependency": None,
        "platforms": ["Windows", "Linux", "Darwin"],
        "options": ["channel"],
    },
    "socketcand": {
        "dependency": None,
        "platforms": ["Linux"],
        "options": ["channel"],
    },
    "neousys": {
        "dependency": None,
        "platforms": ["Windows", "Linux"],
        "options": ["channel", "bitrate"],
    },
    "iscan": {
        "dependency": None,
        "platforms": ["Windows", "Linux"],
        "options": ["channel", "bitrate"],
    },
    "etas": {
        "dependency": None,
        "platforms": ["Windows"],
        "options": ["channel", "bitrate"],
    },
}


def _platform_name() -> str:
    name = platform.system()
    return name if name in {"Windows", "Linux", "Darwin"} else name


def _backend_registry() -> dict:
    if can is None:
        return {}
    return getattr(getattr(can, "interfaces", None), "BACKENDS", {}) or {}


def _module_name(interface: str) -> str:
    target = _backend_registry().get(interface)
    if isinstance(target, (tuple, list)) and target:
        return target[0]
    return f"can.interfaces.{interface}"


def _module_available(interface: str) -> bool:
    module = _module_name(interface)
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _dependency_available(dependency: str | None) -> bool | None:
    if not dependency:
        return None
    module = {
        "canlib": "canlib",
        "vxlapi": "vxlapi",
        "ixxat": "ixxat",
        "serial": "serial",
        "ics": "ics",
        "nixnet": "nixnet",
        "cantact": "cantact",
    }.get(dependency, dependency)
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def get_backend_catalog() -> dict[str, Any]:
    """Return runtime backend inventory plus conservative platform metadata."""
    runtime = _backend_registry()
    interfaces = sorted(set(runtime) | set(BACKEND_PROFILES))
    current_platform = _platform_name()
    result = {}

    for interface in interfaces:
        profile = BACKEND_PROFILES.get(interface, {})
        dependency = profile.get("dependency")
        platforms = profile.get("platforms")
        module_ok = _module_available(interface)
        dependency_ok = _dependency_available(dependency)

        if platforms and current_platform not in platforms:
            status = "platform_not_listed"
        elif not module_ok:
            status = "backend_module_missing"
        elif dependency_ok is False:
            status = "optional_dependency_missing"
        else:
            status = "module_available"

        result[interface] = {
            "interface": interface,
            "module": _module_name(interface),
            "module_available": module_ok,
            "dependency": dependency,
            "dependency_available": dependency_ok,
            "platforms": platforms,
            "current_platform": current_platform,
            "platform_listed": (
                current_platform in platforms if platforms else None
            ),
            "options": profile.get("options", ["channel", "bitrate"]),
            "status": status,
            "capabilities": {
                "can_fd": "unknown",
                "classic_can": "unknown",
            },
        }

    return result


def validate_backend_options(
    interface: str,
    options: dict[str, Any],
    strict: bool = False,
) -> dict[str, Any]:
    """Validate option names without blocking vendor-specific parameters."""
    if not isinstance(options, dict):
        raise TypeError("options must be a dictionary")

    catalog = get_backend_catalog()
    if interface not in catalog:
        raise ValueError(f"Unknown CAN interface: {interface}")

    supported = set(catalog[interface]["options"])
    supplied = set(options)
    unknown = sorted(supplied - supported)

    result = {
        "valid": not (strict and unknown),
        "interface": interface,
        "recognized_options": sorted(supplied & supported),
        "unrecognized_options": unknown,
        "message": (
            "Unknown options may be backend-specific."
            if unknown else "Options recognized."
        ),
    }

    if strict and unknown:
        raise ValueError(
            f"Unrecognized options for {interface}: {', '.join(unknown)}"
        )

    return result


def get_backend_profile(interface: str) -> dict[str, Any] | None:
    return get_backend_catalog().get(interface)


def get_runtime_info() -> dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "python_implementation": platform.python_implementation(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "architecture_bits": platform.architecture()[0],
        "python_can_version": getattr(can, "__version__", None) if can else None,
        "backend_count": len(get_backend_catalog()),
    }
