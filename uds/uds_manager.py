
from uds.transaction_manager import UDSTransactionManager
from transport.isotp_handler import ISOTPHandler
from uds.uds_services import UdsServices
from uds.uds_responses import UdsResponses


class UDSManager:
    """Coordonează comunicarea UDS prin transport ISO-TP."""

    def __init__(self, can_manager, tx_id=0x7E0, rx_id=0x7E8, p2_timeout=None, max_response_time=None):
        self.can_manager = can_manager
        self.transaction_manager = UDSTransactionManager()

        self.transport = ISOTPHandler(
            can_manager=can_manager,
            tx_id=tx_id,
            rx_id=rx_id,
            p2_timeout=p2_timeout,
            max_response_time=max_response_time,
        )

        self.services = UdsServices
        self.responses = UdsResponses

    def send_request(self, payload, on_sent=None):
        if not self.can_manager.connected:
            raise RuntimeError("CAN nu este conectat.")

        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise TypeError("Cererea UDS trebuie să fie bytes, bytearray sau memoryview.")

        payload = bytes(payload)

        if not payload:
            raise ValueError("Cererea UDS nu poate fi goală.")

        # O singură tranzacție UDS poate folosi transportul la un moment dat.
        with self.transaction_manager.transaction():
            self.transport.send(payload)
            if on_sent is not None:
                on_sent()

            if payload[0] == 0x10 and len(payload) >= 2:
                response = self.transport.receive(
                    expected_service_id=payload[0],
                    expected_subfunction=payload[1] & 0x7F,
                )
            else:
                response = self.transport.receive(
                    expected_service_id=payload[0]
                )

            return self.responses.parse_response(response)

    def diagnostic_session_control(self, session_type=0x01):
        request = self.services.diagnostic_session_control(
            session_type
        )
        return self.send_request(request)

    def ecu_reset(self, reset_type=0x01):
        request = self.services.ecu_reset(reset_type)
        return self.send_request(request)

    def read_data_by_identifier(self, did):
        request = self.services.read_data_by_identifier(did)
        return self.send_request(request)

    def write_data_by_identifier(self, did, data):
        """Scrie valoarea unui Data Identifier prin UDS 0x2E."""

        request = self.services.write_data_by_identifier(did, data)
        return self.send_request(request)

    def tester_present(self):
        request = self.services.tester_present()
        return self.send_request(request)

    def clear_diagnostic_information(self, group_of_dtc=0xFFFFFF):
        request = self.services.clear_diagnostic_information(
            group_of_dtc
        )
        return self.send_request(request)

    def receive_roe_notification(self, timeout=0):
        """
        Preia o notificare UDS spontană din coada CANManager.
        """

        return self.can_manager.receive_roe_notification(
            timeout=timeout
        )

    def get_pending_roe_notifications(self):
        """Returnează notificările ROE aflate în așteptare."""

        return self.can_manager.get_pending_roe_notifications()

    def clear_roe_notifications(self):
        """Golește coada notificărilor ROE."""

        self.can_manager.clear_roe_notifications()
