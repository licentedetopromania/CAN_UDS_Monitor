import unittest

from can_module.backend_registry import (
    get_backend_catalog,
    get_backend_profile,
    get_runtime_info,
    validate_backend_options,
)


class BackendRegistryTests(unittest.TestCase):

    def test_catalog_is_populated(self):
        catalog = get_backend_catalog()
        self.assertIsInstance(catalog, dict)
        self.assertIn("virtual", catalog)

    def test_virtual_backend_options(self):
        result = validate_backend_options(
            "virtual",
            {"channel": "test-channel"},
        )
        self.assertTrue(result["valid"])
        self.assertEqual(result["recognized_options"], ["channel"])

    def test_unknown_options_are_reported_not_blocked(self):
        result = validate_backend_options(
            "pcan",
            {"channel": "PCAN_USBBUS1", "vendor_custom_option": True},
        )
        self.assertTrue(result["valid"])
        self.assertIn("vendor_custom_option", result["unrecognized_options"])

    def test_strict_validation_rejects_unknown_options(self):
        with self.assertRaises(ValueError):
            validate_backend_options(
                "pcan", {"vendor_custom_option": True}, strict=True
            )

    def test_unknown_interface_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_backend_options("not_a_backend", {})

    def test_runtime_info(self):
        info = get_runtime_info()
        self.assertIn("system", info)
        self.assertGreater(info["backend_count"], 0)

    def test_profile_lookup(self):
        self.assertIsNotNone(get_backend_profile("virtual"))
        self.assertIsNone(get_backend_profile("not_a_backend"))


if __name__ == "__main__":
    unittest.main()
