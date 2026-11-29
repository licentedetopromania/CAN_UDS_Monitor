import unittest
from unittest.mock import patch

from can_module.adapter_discovery import AdapterDiscovery


class AdapterRegistryIntegrationTests(unittest.TestCase):

    @patch("can_module.adapter_discovery.can.detect_available_configs", return_value=[])
    @patch("can_module.adapter_discovery.AdapterDiscovery.get_backend_inventory", return_value=[])
    @patch(
        "can_module.adapter_discovery.AdapterDiscovery._scan_additional_hardware",
        return_value={
            "pci_candidates": [],
            "pnp_candidates": [],
            "network_can_interfaces": [],
            "warnings": [],
            "errors": [],
        },
    )
    @patch(
        "can_module.adapter_discovery.USBDiscovery.scan",
        return_value={"serial_ports": [], "possible_can_adapters": []},
    )
    def test_scan_exposes_backend_catalog(
        self, usb_scan, hardware_scan, backend_inventory, detect_configs
    ):
        result = AdapterDiscovery().scan()

        self.assertIn("backend_catalog", result)
        self.assertIn("virtual", result["backend_catalog"])
        self.assertIn("pcan", result["backend_catalog"])
        self.assertIn("socketcan", result["backend_catalog"])


if __name__ == "__main__":
    unittest.main()
