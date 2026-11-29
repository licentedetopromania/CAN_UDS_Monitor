
class DIDManager:
    """Gestionează citirea și scrierea DID-urilor ECU-ului virtual."""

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

        # VIN-ul este read-only.
        self.writable_dids = {
            0xF40C,
            0xF405,
            0xF40D,
            0xF40F,
        }

    def read_did(self, did):
        """Returnează valoarea unui DID sau None dacă nu există."""

        encoder = self.did_values.get(did)

        if encoder is None:
            return None

        return encoder()

    def write_did(self, did, data):
        """
        Scrie un DID modificabil.

        Datele sunt interpretate conform formatului de citire
        al fiecărui DID.
        """

        if not isinstance(data, (bytes, bytearray)):
            raise ValueError("Datele DID trebuie să fie bytes sau bytearray.")

        data = bytes(data)

        if did not in self.did_values:
            raise ValueError(f"DID necunoscut: 0x{did:04X}.")

        if did not in self.writable_dids:
            raise ValueError(f"DID-ul 0x{did:04X} este read-only.")

        if did == 0xF40C:
            if len(data) != 2:
                raise ValueError("DID F40C necesită exact 2 bytes.")

            raw_value = int.from_bytes(data, byteorder="big")

            if raw_value % 4 != 0:
                raise ValueError("Valoarea RPM trebuie să fie multiplu de 4.")

            rpm = raw_value // 4
            self.ecu_state.set_engine_rpm(rpm)

        elif did == 0xF405:
            if len(data) != 1:
                raise ValueError("DID F405 necesită exact 1 byte.")

            temperature = data[0] - 40
            self.ecu_state.set_coolant_temperature(temperature)

        elif did == 0xF40D:
            if len(data) != 1:
                raise ValueError("DID F40D necesită exact 1 byte.")

            self.ecu_state.set_vehicle_speed(data[0])

        elif did == 0xF40F:
            if len(data) != 2:
                raise ValueError("DID F40F necesită exact 2 bytes.")

            millivolts = int.from_bytes(data, byteorder="big")

            if millivolts > 20000:
                raise ValueError("Tensiunea nu poate depăși 20 V.")

            self.ecu_state.set_voltage(millivolts / 1000.0)

        return True

    def _encode_vin(self):
        return self.vin.encode("ascii")

    def _encode_rpm(self):
        # RPM = ((A * 256) + B) / 4
        value = int(self.ecu_state.engine_rpm * 4)
        return value.to_bytes(2, byteorder="big")

    def _encode_coolant_temperature(self):
        # Temperatura UDS: valoare + 40
        value = int(self.ecu_state.coolant_temperature + 40)
        return bytes([value])

    def _encode_vehicle_speed(self):
        return bytes([int(self.ecu_state.vehicle_speed)])

    def _encode_voltage(self):
        # Tensiunea este reprezentată în milivolți.
        value = int(self.ecu_state.voltage * 1000)
        return value.to_bytes(2, byteorder="big")

    def supported_dids(self):
        return list(self.did_values.keys())

    def writable_did_list(self):
        return sorted(self.writable_dids)
