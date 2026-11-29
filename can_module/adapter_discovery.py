"""Cross-platform CAN backend and hardware discovery."""

import importlib.metadata
import importlib.util
import platform
import struct
import subprocess
import json
import warnings

import can

from can_module.usb_discovery import USBDiscovery
from can_module.backend_registry import get_backend_catalog


class AdapterDiscovery:
    """Discover CAN backends, drivers and possible hardware."""

    NON_HARDWARE_INTERFACES = {
        "virtual", "udp_multicast", "socketcand"
    }

    PLATFORM_RULES = {
        "socketcan": {"Linux"},
        "nican": {"Windows"},
        "usb2can": {"Windows"},
        "systec": {"Windows", "Linux"},
    }

    OPTIONAL_DEPENDENCIES = {
        "kvaser": ("canlib",),
        "vector": ("vxlapi",),
        "ixxat": ("ixxat",),
        "neovi": ("ics",),
        "nixnet": ("nixnet",),
        "cantact": ("cantact",),
        "serial": ("serial",),
    }

    CONFIGURATION_REQUIRED = {
        "pcan": "Select PCAN device/channel and bitrate.",
        "kvaser": "Select Kvaser channel and bitrate.",
        "vector": "Select Vector channel and bitrate.",
        "ixxat": "Select IXXAT channel and bitrate.",
        "slcan": "Select serial port and SLCAN bitrate.",
        "serial": "Select compatible serial CAN device and port.",
        "gs_usb": "Select compatible USB device/channel.",
        "cantact": "Select CANtact device/channel.",
        "canalystii": "Select CANalyst-II device/channel.",
        "seeedstudio": "Select compatible Seeed device/channel.",
        "robotell": "Select compatible Robotell device/channel.",
        "etas": "Select ETAS device and installed driver.",
        "neousys": "Select Neousys device and installed driver.",
        "neovi": "Select neoVI device and ICS driver.",
        "nican": "Configure NI-CAN device and NI driver.",
        "nixnet": "Configure NI-XNET device and NI driver.",
        "iscan": "Configure ICS device and native driver.",
        "systec": "Select SYSTEC device and UCAN driver.",
        "usb2can": "Select USB2CAN device and driver.",
        "socketcand": "Configure socketcand server and port.",
        "udp_multicast": "Configure multicast network.",
        "socketcan": "Configure Linux CAN network interface.",
    }

    def __init__(self):
        self.system = platform.system()
        self.machine = platform.machine()

    @staticmethod
    def _python_can_version():
        try:
            return importlib.metadata.version("python-can")
        except importlib.metadata.PackageNotFoundError:
            return getattr(can, "__version__", "unknown")

    @staticmethod
    def _module_exists(name):
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ModuleNotFoundError, ValueError):
            return False

    @staticmethod
    def _safe_value(value):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return str(value)

    @staticmethod
    def _distribution_exists(name):
        try:
            importlib.metadata.distribution(name)
            return True
        except importlib.metadata.PackageNotFoundError:
            return False

    def _backend_status(self, interface):
        backend_registry = getattr(can.interfaces, "BACKENDS", {})
        backend_target = backend_registry.get(interface)

        if isinstance(backend_target, (tuple, list)) and backend_target:
            module_name = backend_target[0]
        else:
            module_name = f"can.interfaces.{interface}"

        module_available = self._module_exists(module_name)

        supported_systems = self.PLATFORM_RULES.get(interface)
        platform_compatible = (
            supported_systems is None or self.system in supported_systems
        )

        dependencies = self.OPTIONAL_DEPENDENCIES.get(interface, ())
        dependency_status = {
            dependency: self._module_exists(dependency)
            for dependency in dependencies
        }

        missing_dependencies = [
            name for name, available in dependency_status.items()
            if not available
        ]

        if interface == "virtual":
            status = "available"
            details = "Virtual CAN backend; no physical hardware required."
        elif not platform_compatible:
            status = "unsupported_platform"
            details = (
                f"Backend is configured for "
                f"{', '.join(sorted(supported_systems))}; "
                f"current platform is {self.system}."
            )
        elif not module_available:
            status = "module_unavailable"
            details = f"Python backend module not found: {module_name}"
        elif missing_dependencies:
            status = "driver_required"
            details = (
                "Missing optional dependencies: "
                + ", ".join(missing_dependencies)
            )
        elif interface in self.CONFIGURATION_REQUIRED:
            status = "manual_configuration"
            details = self.CONFIGURATION_REQUIRED[interface]
        else:
            status = "module_available"
            details = (
                "Python backend module found. Native driver and hardware "
                "availability have not been verified."
            )

        return {
            "interface": interface,
            "registered": interface in can.VALID_INTERFACES,
            "module_available": module_available,
            "platform_compatible": platform_compatible,
            "supported_platforms": (
                sorted(supported_systems)
                if supported_systems else ["Windows", "Linux", "Darwin"]
            ),
            "dependencies": dependency_status,
            "status": status,
            "details": details,
            "hardware_verified": False,
        }

    def get_backend_inventory(self):
        return [
            self._backend_status(interface)
            for interface in sorted(can.VALID_INTERFACES)
        ]

    @classmethod
    def _is_possible_can_serial(cls, port):
        text = " ".join(
            str(port.get(key) or "")
            for key in (
                "name", "description", "manufacturer",
                "product", "hwid"
            )
        ).lower()

        indicators = USBDiscovery.CAN_NAME_INDICATORS

        if any(indicator in text for indicator in indicators):
            return True

        vid = port.get("vid")
        return isinstance(vid, int) and vid in USBDiscovery.CAN_VENDOR_IDS


    @staticmethod
    def _run_inventory_command(command, timeout=12):
        """Execută o comandă de inventariere fără a bloca scanarea."""
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            return result.stdout.strip(), result.stderr.strip()
        except (OSError, subprocess.TimeoutExpired) as error:
            return "", str(error)

    @staticmethod
    def _looks_like_can_device(value):
        import re
        text = str(value or "").lower()
        patterns = (
            r"\bcan[- _]?bus\b",
            r"\bcan[- _]?fd\b",
            r"\bpcan\b",
            r"\bkvaser\b",
            r"\bvector\b",
            r"\bixxat\b",
            r"\bcanable\b",
            r"\bcandlelight\b",
            r"\bcanalyst\b",
            r"\bcanusb\b",
            r"\bcan[- _]?tact\b",
            r"\bpeak[- _]?system\b",
            r"\bsystec\b",
            r"\bneovi\b",
            r"\bvaluecan\b",
            r"\bcan[- _]?controller\b",
            r"\bcan[- _]?interface\b",
            r"\bcan[- _]?adapter\b",
            r"\bcan[- _]?analyzer\b",
            r"\besd[- _]?electronics\b",
        )
        return any(re.search(pattern, text) for pattern in patterns)

    def _scan_additional_hardware(self):
        """Detectează candidați CAN PCI, Plug-and-Play și SocketCAN."""
        from pathlib import Path

        result = {
            "pci_candidates": [],
            "pnp_candidates": [],
            "network_can_interfaces": [],
            "warnings": [],
            "errors": [],
        }

        if self.system == "Linux":
            pci_root = Path("/sys/bus/pci/devices")
            if pci_root.exists():
                for device in pci_root.iterdir():
                    fields = {}
                    for key in ("vendor", "device", "class"):
                        try:
                            fields[key] = (device / key).read_text().strip()
                        except OSError:
                            pass

                    try:
                        uevent = (device / "uevent").read_text()
                    except OSError:
                        uevent = ""

                    output, _ = self._run_inventory_command(
                        ["lspci", "-Dnn", "-s", device.name], timeout=5
                    )
                    description = output or uevent

                    if self._looks_like_can_device(description):
                        result["pci_candidates"].append({
                            "source": "linux_sysfs_pci",
                            "address": device.name,
                            "vendor_id": fields.get("vendor"),
                            "device_id": fields.get("device"),
                            "class": fields.get("class"),
                            "description": description[:1000],
                            "confidence": "possible",
                        })

            output, error = self._run_inventory_command(
                ["ip", "-details", "-json", "link", "show"]
            )
            if output:
                try:
                    links = json.loads(output)
                    for link in links:
                        info = link.get("linkinfo") or {}
                        if str(info.get("info_kind", "")).lower() == "can":
                            result["network_can_interfaces"].append({
                                "name": link.get("ifname"),
                                "state": link.get("operstate"),
                                "kind": "can",
                                "source": "linux_iproute2",
                                "confidence": "strong",
                            })
                except (ValueError, TypeError) as exc:
                    result["warnings"].append(
                        f"Nu am putut interpreta interfețele Linux: {exc}"
                    )
            elif error:
                result["warnings"].append(
                    f"Inventarul SocketCAN nu este disponibil: {error}"
                )

        elif self.system == "Darwin":
            output, error = self._run_inventory_command([
                "ioreg", "-p", "IOService", "-l", "-w", "0"
            ], timeout=20)

            if output:
                lines = output.splitlines()
                for index, line in enumerate(lines):
                    if self._looks_like_can_device(line):
                        context = "\n".join(
                            lines[max(0, index - 2):min(len(lines), index + 4)]
                        )
                        result["pci_candidates"].append({
                            "source": "macos_ioreg",
                            "description": context[:1200],
                            "confidence": "possible",
                        })
            elif error:
                result["warnings"].append(
                    f"Inventarul I/O Registry nu este disponibil: {error}"
                )

        elif self.system == "Windows":
            command = [
                "powershell", "-NoProfile", "-NonInteractive",
                "-Command",
                (
                    "Get-PnpDevice -PresentOnly | "
                    "Select-Object Class,FriendlyName,InstanceId,Status "
                    "| ConvertTo-Json -Compress"
                ),
            ]
            output, error = self._run_inventory_command(command, timeout=25)

            if output:
                try:
                    devices = json.loads(output)
                    if isinstance(devices, dict):
                        devices = [devices]

                    for device in devices:
                        description = " ".join(
                            str(device.get(key) or "")
                            for key in ("Class", "FriendlyName", "InstanceId")
                        )
                        if self._looks_like_can_device(description):
                            result["pnp_candidates"].append({
                                "source": "windows_pnp",
                                "class": device.get("Class"),
                                "name": device.get("FriendlyName"),
                                "instance_id": device.get("InstanceId"),
                                "status": device.get("Status"),
                                "confidence": "possible",
                            })
                except (ValueError, TypeError) as exc:
                    result["warnings"].append(
                        f"Nu am putut interpreta inventarul PnP: {exc}"
                    )
            elif error:
                result["warnings"].append(
                    f"Inventarul Windows PnP nu este disponibil: {error}"
                )

        return result

    def scan(self):
        detected_adapters = []
        possible_can_configs = []
        serial_configs = []
        non_hardware_configs = []
        scan_warnings = []
        errors = []

        usb_inventory = USBDiscovery().scan()
        hardware_inventory = self._scan_additional_hardware()
        serial_ports = usb_inventory.get("serial_ports", [])

        serial_by_device = {
            port.get("device"): port
            for port in serial_ports
            if port.get("device")
        }

        try:
            with warnings.catch_warnings(record=True) as captured:
                warnings.simplefilter("always")
                configurations = can.detect_available_configs()

                scan_warnings.extend(
                    str(item.message) for item in captured
                )

            if configurations is None:
                configurations = []

            if isinstance(configurations, dict):
                configurations = [configurations]

            for config in configurations:
                if not isinstance(config, dict):
                    continue

                interface = config.get("interface")
                if not interface:
                    continue

                interface = str(interface).lower()

                normalized = {
                    str(key): self._safe_value(value)
                    for key, value in config.items()
                }
                normalized["interface"] = interface

                if interface not in can.VALID_INTERFACES:
                    normalized["status"] = "unknown_backend"
                    non_hardware_configs.append(normalized)
                    continue

                if interface in self.NON_HARDWARE_INTERFACES:
                    normalized["status"] = "non_hardware_interface"
                    non_hardware_configs.append(normalized)
                    continue

                if interface == "serial":
                    channel = config.get("channel")
                    port = serial_by_device.get(channel)

                    if port and self._is_possible_can_serial(port):
                        normalized["status"] = (
                            "possible_can_adapter_configuration"
                        )
                        possible_can_configs.append(normalized)
                    else:
                        normalized["status"] = (
                            "unidentified_serial_device"
                        )
                        serial_configs.append(normalized)
                    continue

                normalized["status"] = "detected_configuration"

                if normalized not in detected_adapters:
                    detected_adapters.append(normalized)

        except Exception as error:
            errors.append(str(error))

        backends = self.get_backend_inventory()
        backend_catalog = get_backend_catalog()

        physical_detected = bool(detected_adapters)
        possible_detected = bool(
            possible_can_configs
            or usb_inventory.get("possible_can_adapters")
            or hardware_inventory["pci_candidates"]
            or hardware_inventory["pnp_candidates"]
            or hardware_inventory["network_can_interfaces"]
        )

        return {
            "platform": {
                "system": self.system,
                "machine": self.machine,
                "release": platform.release(),
                "version": platform.version(),
                "platform": platform.platform(),
                "mac_version": platform.mac_ver()[0] or None,
                "windows_version": platform.win32_ver()[0] or None,
                "python_version": platform.python_version(),
                "python_implementation": platform.python_implementation(),
                "python_bits": struct.calcsize("P") * 8,
                "python_can_version": self._python_can_version(),
            },
            "backends": backends,
            "backend_catalog": backend_catalog,
            "backend_summary": {
                "total": len(backends),
                "available": sum(
                    item["status"] == "available" for item in backends
                ),
                "module_available": sum(
                    item["module_available"] for item in backends
                ),
                "manual_configuration": sum(
                    item["status"] == "manual_configuration"
                    for item in backends
                ),
                "driver_required": sum(
                    item["status"] == "driver_required"
                    for item in backends
                ),
                "unsupported_platform": sum(
                    item["status"] == "unsupported_platform"
                    for item in backends
                ),
            },
            "detected_adapters": detected_adapters,
            "possible_can_configs": possible_can_configs,
            "serial_configs": serial_configs,
            "non_hardware_configs": non_hardware_configs,
            "warnings": scan_warnings,
            "errors": errors,
            "physical_adapter_detected": physical_detected,
            "possible_can_adapter_detected": possible_detected,
            "usb_inventory": usb_inventory,
            "hardware_inventory": hardware_inventory,
        }
