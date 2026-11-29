import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import can

from can_module.can_manager import CANManager


class CANManagerPlatformTests(unittest.TestCase):

    def setUp(self):
        self.logger = Mock()
        self.logger.log_tx = Mock()
        self.logger.log_rx = Mock()

        patcher = patch(
            "can_module.can_manager.DataLogger",
            return_value=self.logger,
        )
        self.addCleanup(patcher.stop)
        patcher.start()

        self.manager = CANManager()

    def tearDown(self):
        self.manager.disconnect()

    def test_virtual_connection(self):
        self.assertTrue(self.manager.connect_virtual(
            channel=f"test_{uuid4().hex}"
        ))
        self.assertTrue(self.manager.connected)
        self.assertEqual(self.manager.interface, "virtual")

    def test_virtual_transmit_and_receive(self):
        channel = f"test_{uuid4().hex}"
        peer = can.Bus(
            interface="virtual",
            channel=channel,
            receive_own_messages=False,
        )
        self.addCleanup(peer.shutdown)

        self.assertTrue(self.manager.connect_virtual(channel))
        sent = self.manager.send_message(
            0x7E0, bytes([0x02, 0x10, 0x01])
        )
        received = peer.recv(timeout=1.0)

        self.assertIsNotNone(received)
        self.assertEqual(received.arbitration_id, 0x7E0)
        self.assertEqual(received.data, sent.data)
        self.logger.log_tx.assert_called_once()

    @patch("can_module.can_manager.can.Bus")
    def test_backend_receives_vendor_options(self, bus_factory):
        bus_factory.return_value = Mock()

        self.assertTrue(self.manager.connect_hardware(
            "pcan",
            "PCAN_USBBUS1",
            bitrate=500000,
            backend_options={
                "fd": True,
                "data_bitrate": 2000000,
            },
        ))

        options = bus_factory.call_args.kwargs
        self.assertEqual(options["interface"], "pcan")
        self.assertEqual(options["channel"], "PCAN_USBBUS1")
        self.assertEqual(options["bitrate"], 500000)
        self.assertTrue(options["fd"])
        self.assertEqual(options["data_bitrate"], 2000000)

    @patch("can_module.can_manager.can.Bus")
    def test_socketcan_does_not_receive_bitrate(self, bus_factory):
        bus_factory.return_value = Mock()

        self.assertTrue(self.manager.connect_hardware(
            "socketcan",
            "can0",
            bitrate=500000,
        ))

        self.assertNotIn("bitrate", bus_factory.call_args.kwargs)

    @patch("can_module.can_manager.can.Bus")
    def test_repeated_connection_does_not_reopen_bus(self, bus_factory):
        bus_factory.return_value = Mock()

        self.assertTrue(self.manager.connect_hardware(
            "pcan", "PCAN_USBBUS1", bitrate=500000
        ))
        self.assertTrue(self.manager.connect_hardware(
            "pcan", "PCAN_USBBUS1", bitrate=500000
        ))

        bus_factory.assert_called_once()

    @patch("can_module.can_manager.can.Bus")
    def test_changing_configuration_requires_disconnect(self, bus_factory):
        bus_factory.return_value = Mock()

        self.manager.connect_hardware("pcan", "PCAN_USBBUS1")

        with self.assertRaises(RuntimeError):
            self.manager.connect_hardware("pcan", "PCAN_USBBUS2")

    @patch("can_module.can_manager.can.Bus")
    def test_connection_failure_resets_state(self, bus_factory):
        bus_factory.side_effect = RuntimeError("simulated driver error")

        self.assertFalse(self.manager.connect_hardware(
            "pcan", "PCAN_USBBUS1"
        ))
        self.assertFalse(self.manager.connected)
        self.assertIsNone(self.manager.bus)
        self.assertIsNone(self.manager._connection_config)

    @patch("can_module.can_manager.can.Bus")
    def test_can_fd_transmission(self, bus_factory):
        fake_bus = Mock()
        bus_factory.return_value = fake_bus

        self.manager.connect_hardware(
            "pcan",
            "PCAN_USBBUS1",
            fd=True,
            data_bitrate=2000000,
        )

        message = self.manager.send_message(
            0x123,
            bytes(range(12)),
            is_fd=True,
        )

        self.assertTrue(message.is_fd)
        fake_bus.send.assert_called_once()

    def test_classic_can_rejects_more_than_eight_bytes(self):
        self.manager.connect_virtual(f"test_{uuid4().hex}")

        with self.assertRaises(ValueError):
            self.manager.send_message(0x123, bytes(range(9)))

    def test_fd_requires_fd_connection(self):
        self.manager.connect_virtual(f"test_{uuid4().hex}")

        with self.assertRaises(ValueError):
            self.manager.send_message(
                0x123, bytes(range(12)), is_fd=True
            )

    def test_invalid_can_identifier_is_rejected(self):
        self.manager.connect_virtual(f"test_{uuid4().hex}")

        with self.assertRaises(ValueError):
            self.manager.send_message(0x800, b"\x01")

    def test_disconnect_resets_connection_state(self):
        self.manager.connect_virtual(f"test_{uuid4().hex}")
        self.manager.disconnect()

        self.assertFalse(self.manager.connected)
        self.assertIsNone(self.manager.bus)
        self.assertIsNone(self.manager.interface)
        self.assertIsNone(self.manager._connection_config)


if __name__ == "__main__":
    unittest.main()
