
class UdsResponses:
    """Interpretarea răspunsurilor UDS conform ISO 14229."""

    NRC_CODES = {
        0x10: "General Reject",
        0x11: "Service Not Supported",
        0x12: "SubFunction Not Supported",
        0x13: "Incorrect Message Length or Invalid Format",
        0x14: "Response Too Long",
        0x21: "Busy Repeat Request",
        0x22: "Conditions Not Correct",
        0x24: "Request Sequence Error",
        0x31: "Request Out Of Range",
        0x33: "Security Access Denied",
        0x35: "Invalid Key",
        0x36: "Exceeded Number Of Attempts",
        0x37: "Required Time Delay Not Expired",
        0x70: "Upload Download Not Accepted",
        0x71: "Transfer Data Suspended",
        0x72: "General Programming Failure",
        0x73: "Wrong Block Sequence Counter",
        0x78: "Response Pending",
        0x7E: "SubFunction Not Supported In Active Session",
        0x7F: "Service Not Supported In Active Session",
        0x81: "RPM Too High",
        0x82: "RPM Too Low",
        0x83: "Engine Is Running",
        0x84: "Engine Is Not Running",
        0x85: "Engine Run Time Too Low",
        0x86: "Temperature Too High",
        0x87: "Temperature Too Low",
        0x88: "Vehicle Speed Too High",
        0x89: "Vehicle Speed Too Low",
        0x8A: "Throttle/Pedal Too High",
        0x8B: "Throttle/Pedal Too Low",
        0x8C: "Transmission Range Not In Neutral",
        0x8D: "Transmission Range Not In Gear",
        0x8F: "Brake Switch Not Closed",
        0x90: "Shifter Lever Not In Park",
        0x91: "Torque Converter Clutch Locked",
        0x92: "Voltage Too High",
        0x93: "Voltage Too Low",
    }

    @classmethod
    def parse_response(cls, response):
        """Interpretează un payload UDS și returnează rezultatul."""

        if not isinstance(response, (bytes, bytearray, memoryview)):
            raise TypeError("Răspunsul UDS trebuie să fie bytes, bytearray sau memoryview.")

        response = bytes(response)

        if not response:
            raise ValueError("Răspunsul UDS este gol.")

        service_id = response[0]

        # Negative Response
        if service_id == 0x7F:
            if len(response) < 3:
                raise ValueError("Răspuns UDS negativ incomplet.")

            requested_service = response[1]
            nrc = response[2]

            return {
                "type": "negative",
                "positive": False,
                "service_id": requested_service,
                "nrc": nrc,
                "description": cls.NRC_CODES.get(
                    nrc, "Unknown Negative Response Code"
                ),
                "pending": nrc == 0x78,
                "payload": response[3:],
            }

        # Positive Response
        if service_id < 0x40:
            raise ValueError("Service ID invalid pentru răspuns pozitiv.")

        return {
            "type": "positive",
            "positive": True,
            "service_id": service_id - 0x40,
            "response_id": service_id,
            "nrc": None,
            "description": "Positive Response",
            "pending": False,
            "payload": response[1:],
        }

    @classmethod
    def is_positive_response(cls, response):
        return cls.parse_response(response)["positive"]

    @classmethod
    def is_negative_response(cls, response):
        return cls.parse_response(response)["type"] == "negative"

    @classmethod
    def get_nrc_description(cls, nrc):
        if not isinstance(nrc, int) or not 0 <= nrc <= 0xFF:
            raise ValueError("NRC trebuie să fie între 0 și 255.")

        return cls.NRC_CODES.get(
            nrc, "Unknown Negative Response Code"
        )
