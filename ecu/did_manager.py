
class DIDManager:
    """Gestionează identificatorii de date ai ECU-ului virtual."""

    def __init__(self, ecu_state, vin="WVWZZZ1JZXW000001"):
        self.ecu_state = ecu_state
        self.vin = vin

        self.did_values = {
            0xF190: self._encode_vin,
            0xF40C: self._encode_rpm,
            0xF405: self._encode_coolant_temperature,
            0xF40D: self._encode_vehicle_speed,
            0xF40F: self._encode_voltage,
        }

    def read_did(self, did):
        """Returnează valoarea unui DID sau None dacă nu există."""

        encoder = self.did_values.get(did)

        if encoder is None:
            return None

        return encoder()

    def _encode_vin(self):
        return self.vin.encode("ascii")

    def _encode_rpm(self):
        # RPM = ((A * 256) + B) / 4
        value = int(self.ecu_state.engine_rpm * 4)
        return value.to_bytes(2, byteorder="big")

    def _encode_coolant_temperature(self):
        # Temperatura UDS OBD: valoare + 40
        value = int(self.ecu_state.coolant_temperature + 40)
        return bytes([value])

    def _encode_vehicle_speed(self):
        return bytes([int(self.ecu_state.vehicle_speed)])

    def _encode_voltage(self):
        # Valoare reprezentată în milivolți
        value = int(self.ecu_state.voltage * 1000)
        return value.to_bytes(2, byteorder="big")

    def supported_dids(self):
        return list(self.did_values.keys())
