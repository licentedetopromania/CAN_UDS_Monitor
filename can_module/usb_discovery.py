"""Cross-platform USB and serial discovery for CAN adapters."""

import json
import platform
import plistlib
import re
import subprocess
from pathlib import Path

from serial.tools import list_ports


class USBDiscovery:
    """Discover USB devices and identify possible CAN adapters."""

    CAN_NAME_INDICATORS = (
        "canable", "candlelight", "can bus", "can-bus",
        "peak", "pcan", "kvaser", "vector", "ixxat",
        "lawicel", "systec", "valuecan", "neovi",
        "canusb", "cantact", "gs_usb", "usb-can", "usbcan",
        "obdlink", "can interface", "canalyst", "canalystii",
        "seeed", "mcp2515", "mcp2517", "mcp2518",
        "zlg", "周立功", "innomaker", "waveshare",
        "robotell", "esd electronics", "technica",
        "neousys", "ics electronics", "pcan-usb",
        "usb2can", "can2040", "canfd", "can-fd",
        "can adapter", "can analyzer", "can analyzer",
        "can transceiver", "usbcan analyzer",
    )

    # VID values identifying CAN manufacturers, not generic USB chip vendors.
    # A VID alone is only an indication, never proof of CAN functionality.
    CAN_VENDOR_IDS = {
        0x0C72,  # PEAK-System
    }

    # Generic USB-to-serial/controller vendors. These are not CAN evidence.
    GENERIC_USB_VENDOR_IDS = {
        0x0403,  # FTDI
        0x10C4,  # Silicon Labs
        0x1A86,  # QinHeng / CH340
        0x067B,  # Prolific
        0x0483,  # STMicroelectronics
        0x1209,  # pid.codes
        0x2E8A,  # Raspberry Pi
        0x2341,  # Arduino
        0x2A03,  # Arduino
        0x0451,  # Texas Instruments
        0x04D8,  # Microchip
        0x16C0,  # Van Ooijen
    }

    def __init__(self):
        self.system = platform.system()

    @staticmethod
    def _run(command, timeout=25):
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
            if result.returncode == 0:
                return result.stdout
        except (OSError, subprocess.TimeoutExpired):
            pass
        return None

    @staticmethod
    def _number(value):
        if value is None:
            return None

        try:
            if isinstance(value, str):
                value = value.strip()
                if not value:
                    return None
                if value.lower().startswith("0x"):
                    return int(value, 16)
                if re.fullmatch(r"[0-9a-fA-F]{4}", value):
                    return int(value, 16)
                return int(value)
            return int(value)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _clean(value):
        if value is None:
            return None
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        if isinstance(value, (str, int, float, bool)):
            return value
        return str(value)

    @classmethod
    def _walk_ioreg(cls, node):
        devices = []

        if isinstance(node, dict):
            props = node.get("IORegistryEntryProperties", node)

            if isinstance(props, dict):
                name = (
                    props.get("USB Product Name")
                    or props.get("kUSBProductString")
                    or props.get("IORegistryEntryName")
                    or props.get("IOUSBHostDevice")
                )

                manufacturer = (
                    props.get("USB Vendor Name")
                    or props.get("kUSBVendorString")
                )

                vid = props.get("idVendor")
                pid = props.get("idProduct")

                if name or manufacturer or vid is not None or pid is not None:
                    devices.append({
                        "name": cls._clean(name) or "Unknown USB device",
                        "manufacturer": cls._clean(manufacturer) or "Unknown",
                        "vid": cls._number(vid),
                        "pid": cls._number(pid),
                        "source": "macOS I/O Registry",
                        "location_id": cls._clean(
                            props.get("locationID")
                        ),
                    })

            for value in node.values():
                if isinstance(value, (dict, list)):
                    devices.extend(cls._walk_ioreg(value))

        elif isinstance(node, list):
            for item in node:
                devices.extend(cls._walk_ioreg(item))

        return devices

    def _scan_macos(self):
        output = self._run([
            "ioreg", "-a", "-p", "IOUSB",
            "-r", "-c", "IOUSBHostDevice",
        ])

        if not output:
            return [], ["Could not read macOS USB registry."]

        try:
            data = plistlib.loads(output.encode("utf-8"))
            return self._walk_ioreg(data), []
        except (plistlib.InvalidFileException, ValueError):
            return [], ["Could not parse macOS USB registry."]

    def _scan_windows(self):
        script = r"""
        $ErrorActionPreference = 'Stop'
        $items = @(
            Get-PnpDevice -PresentOnly |
            Where-Object {
                $_.InstanceId -match '^(USB|USBSTOR)\\'
            } |
            ForEach-Object {
                [PSCustomObject]@{
                    FriendlyName = $_.FriendlyName
                    Manufacturer = $_.Manufacturer
                    InstanceId = $_.InstanceId
                    Class = $_.Class
                    Status = $_.Status
                    Problem = $_.Problem
                    Service = $_.Service
                }
            }
        )
        ConvertTo-Json -InputObject $items -Depth 4 -Compress
        """

        output = self._run([
            "powershell.exe", "-NoProfile",
            "-NonInteractive", "-Command", script,
        ])

        if not output:
            output = self._run([
                "pwsh", "-NoProfile",
                "-NonInteractive", "-Command", script,
            ])

        if not output:
            return [], [
                "Could not enumerate Windows USB devices. "
                "PowerShell Get-PnpDevice may be unavailable."
            ]

        try:
            data = json.loads(output)
            if isinstance(data, dict):
                data = [data]

            devices = []

            for item in data:
                instance = item.get("InstanceId") or ""

                match = re.search(
                    r"VID_([0-9A-F]{4}).*?PID_([0-9A-F]{4})",
                    instance,
                    re.IGNORECASE,
                )

                devices.append({
                    "name": item.get("FriendlyName") or "Unknown USB device",
                    "manufacturer": item.get("Manufacturer") or "Unknown",
                    "vid": int(match.group(1), 16) if match else None,
                    "pid": int(match.group(2), 16) if match else None,
                    "instance_id": instance,
                    "device_class": item.get("Class"),
                    "status": item.get("Status"),
                    "problem": item.get("Problem"),
                    "service": item.get("Service"),
                    "source": "Windows Plug and Play",
                })

            return devices, []

        except (json.JSONDecodeError, AttributeError, TypeError):
            return [], ["Could not parse Windows USB information."]

    @staticmethod
    def _read_sysfs(path, filename):
        try:
            return (path / filename).read_text().strip()
        except (OSError, UnicodeError):
            return None

    def _scan_linux(self):
        root = Path("/sys/bus/usb/devices")

        if not root.exists():
            return [], ["Linux USB sysfs is unavailable."]

        devices = []

        for path in root.iterdir():
            vid = self._read_sysfs(path, "idVendor")
            pid = self._read_sysfs(path, "idProduct")

            if not vid or not pid:
                continue

            driver = None
            try:
                driver_path = path / "driver"
                if driver_path.exists():
                    driver = driver_path.resolve().name
            except OSError:
                pass

            devices.append({
                "name": (
                    self._read_sysfs(path, "product")
                    or "Unknown USB device"
                ),
                "manufacturer": (
                    self._read_sysfs(path, "manufacturer") or "Unknown"
                ),
                "vid": self._number(vid),
                "pid": self._number(pid),
                "serial_number": self._read_sysfs(path, "serial"),
                "bus_number": self._read_sysfs(path, "busnum"),
                "device_number": self._read_sysfs(path, "devnum"),
                "device_class": self._read_sysfs(path, "bDeviceClass"),
                "driver": driver,
                "sysfs_path": str(path),
                "source": "Linux USB sysfs",
            })

        return devices, []

    @staticmethod
    def _scan_serial_ports():
        ports = []
        errors = []

        try:
            for port in list_ports.comports():
                ports.append({
                    "device": port.device,
                    "name": port.name,
                    "description": port.description,
                    "manufacturer": port.manufacturer,
                    "product": port.product,
                    "vid": port.vid,
                    "pid": port.pid,
                    "serial_number": port.serial_number,
                    "hwid": port.hwid,
                    "interface": port.interface,
                    "location": getattr(port, "location", None),
                })
        except Exception as error:
            errors.append(f"Serial port scan failed: {error}")

        return ports, errors

    @classmethod
    def _classify_details(cls, device):
        name_text = " ".join(
            str(device.get(key) or "")
            for key in (
                "name", "manufacturer", "product",
                "description", "hwid", "instance_id",
                "device_class", "service",
            )
        ).lower()

        matched_names = [
            indicator for indicator in cls.CAN_NAME_INDICATORS
            if indicator in name_text
        ]

        if matched_names:
            return {
                "classification": "possible_can_adapter",
                "confidence": "name_match",
                "classification_reason": (
                    "CAN-related identifier found: "
                    + ", ".join(matched_names)
                ),
            }

        vid = device.get("vid")

        if isinstance(vid, int) and vid in cls.CAN_VENDOR_IDS:
            return {
                "classification": "possible_can_adapter",
                "confidence": "vendor_match",
                "classification_reason": (
                    f"Known CAN manufacturer VID: 0x{vid:04X}; "
                    "product identity still needs verification."
                ),
            }

        if isinstance(vid, int) and vid in cls.GENERIC_USB_VENDOR_IDS:
            return {
                "classification": "unknown_usb_device",
                "confidence": "unknown",
                "classification_reason": (
                    "Generic USB controller/serial vendor. "
                    "It may be used inside a CAN adapter, but VID alone "
                    "does not identify a CAN device."
                ),
            }

        return {
            "classification": "unknown_usb_device",
            "confidence": "unknown",
            "classification_reason": (
                "No known CAN product name or manufacturer match."
            ),
        }

    @classmethod
    def _classify(cls, device):
        return cls._classify_details(device)["classification"]

    @staticmethod
    def _merge_devices(devices):
        merged = {}

        for device in devices:
            vid = device.get("vid")
            pid = device.get("pid")
            serial = device.get("serial_number")

            if vid is not None and pid is not None:
                key = ("usb", vid, pid, serial)
            else:
                key = (
                    device.get("source"),
                    device.get("instance_id"),
                    device.get("name"),
                )

            if key not in merged:
                merged[key] = dict(device)
                continue

            current = merged[key]

            for field, value in device.items():
                if field == "serial_ports":
                    existing = current.setdefault("serial_ports", [])
                    for port in value or []:
                        if port and port not in existing:
                            existing.append(port)
                elif current.get(field) in (None, "", "Unknown") and value not in (
                    None, ""
                ):
                    current[field] = value

        return list(merged.values())

    def scan(self):
        if self.system == "Darwin":
            devices, usb_errors = self._scan_macos()
        elif self.system == "Windows":
            devices, usb_errors = self._scan_windows()
        elif self.system == "Linux":
            devices, usb_errors = self._scan_linux()
        else:
            devices, usb_errors = [], [
                f"USB discovery is not implemented for {self.system}."
            ]

        serial_ports, serial_errors = self._scan_serial_ports()

        # Associate USB serial interfaces with their parent USB devices.
        for port in serial_ports:
            port["classification"] = self._classify(port)
            port.update(self._classify_details(port))

            if port.get("vid") is None or port.get("pid") is None:
                continue

            match = next(
                (
                    device for device in devices
                    if device.get("vid") == port.get("vid")
                    and device.get("pid") == port.get("pid")
                    and (
                        not device.get("serial_number")
                        or not port.get("serial_number")
                        or device.get("serial_number")
                        == port.get("serial_number")
                    )
                ),
                None,
            )

            if match is None:
                devices.append({
                    "name": (
                        port.get("product")
                        or port.get("description")
                        or "USB serial device"
                    ),
                    "manufacturer": port.get("manufacturer") or "Unknown",
                    "vid": port.get("vid"),
                    "pid": port.get("pid"),
                    "serial_number": port.get("serial_number"),
                    "source": "Serial port enumeration",
                })
                match = devices[-1]

            serial_list = match.setdefault("serial_ports", [])
            if port.get("device") and port["device"] not in serial_list:
                serial_list.append(port["device"])

        devices = self._merge_devices(devices)

        for device in devices:
            device.update(self._classify_details(device))

        possible = [
            device for device in devices
            if device["classification"] == "possible_can_adapter"
        ]

        possible_serial = [
            port for port in serial_ports
            if port["classification"] == "possible_can_adapter"
        ]

        return {
            "platform": self.system,
            "system_version": platform.release(),
            "architecture": platform.machine(),
            "devices": devices,
            "possible_can_adapters": possible,
            "serial_ports": serial_ports,
            "possible_can_serial_ports": possible_serial,
            "device_count": len(devices),
            "possible_can_adapter_count": len(possible),
            "errors": usb_errors + serial_errors,
            "usb_errors": usb_errors,
            "serial_errors": serial_errors,
        }
