
class ECUState:
    """Starea internă a unui ECU virtual."""

    def __init__(self):
        self.session = 0x01
        self.security_unlocked = False
        self.ignition_on = True
        self.engine_running = False

        self.voltage = 12.6
        self.coolant_temperature = 90
        self.engine_rpm = 0
        self.vehicle_speed = 0

        self.reset_count = 0
        self.communication_active = True
        self.engine_start_guard = None

    def set_engine_start_guard(self, guard):
        """Configurează condiția care autorizează pornirea motorului."""
        if guard is not None and not callable(guard):
            raise ValueError("Condiția de pornire trebuie să fie apelabilă.")

        self.engine_start_guard = guard

    def set_session(self, session):
        if session not in (0x01, 0x02, 0x03):
            raise ValueError("Sesiune UDS invalidă.")

        self.session = session
        return True

    def reset(self, reset_type=0x01):
        if reset_type not in (0x01, 0x02, 0x03):
            raise ValueError("Tip de resetare invalidă.")

        self.reset_count += 1
        self.session = 0x01
        self.security_unlocked = False

        self.engine_running = False
        self.engine_rpm = 0

        return True

    def set_voltage(self, voltage):
        if not 0 <= voltage <= 20:
            raise ValueError("Tensiune invalidă.")

        self.voltage = float(voltage)

    def set_engine_rpm(self, rpm, update_engine_state=True):
        if not 0 <= rpm <= 10000:
            raise ValueError("Turație invalidă.")

        if update_engine_state and rpm > 0:
            if (
                self.engine_start_guard is not None
                and not self.engine_start_guard()
            ):
                raise ValueError(
                    "Pornirea motorului este interzisă: Fuel Pump este OFF."
                )

        self.engine_rpm = rpm

        if update_engine_state:
            self.engine_running = rpm > 0

    def set_coolant_temperature(self, temperature):
        if not -40 <= temperature <= 215:
            raise ValueError("Temperatură invalidă.")

        self.coolant_temperature = temperature

    def set_vehicle_speed(self, speed):
        if not 0 <= speed <= 255:
            raise ValueError("Viteză invalidă.")

        self.vehicle_speed = speed
