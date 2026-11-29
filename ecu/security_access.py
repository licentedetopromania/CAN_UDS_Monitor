
import secrets
import hmac


class SecurityAccess:
    """
    UDS Security Access (SID 0x27).

    Algoritm demonstrativ:
    - Seed de 4 bytes generat aleatoriu.
    - Key = Seed XOR 0xA5C39E71.

    Acest algoritm este destinat simulatorului, nu unui ECU real.
    """

    MAX_ATTEMPTS = 3
    KEY_MASK = 0xA5C39E71

    def __init__(self, state=None):
        self.state = state
        self._seed = None
        self._unlocked = False
        self._failed_attempts = 0
        self._sync_state()

    @property
    def is_unlocked(self):
        return self._unlocked

    @property
    def failed_attempts(self):
        return self._failed_attempts

    def _sync_state(self):
        """Sincronizează starea Security Access cu ECUState."""
        if self.state is not None:
            self.state.security_unlocked = self._unlocked

    @property
    def is_locked(self):
        """Indică dacă a fost atins numărul maxim de încercări."""
        return self._failed_attempts >= self.MAX_ATTEMPTS

    def generate_seed(self):
        """Generează un seed nou fără a reseta contorul de eșecuri."""
        if self.is_locked:
            return None

        self._seed = secrets.token_bytes(4)
        self._unlocked = False
        self._sync_state()
        return self._seed

    def calculate_key(self, seed):
        """Calculează cheia demonstrativă pentru seed-ul primit."""
        if not isinstance(seed, (bytes, bytearray)):
            raise TypeError("Seed must be bytes or bytearray")

        if len(seed) != 4:
            raise ValueError("Seed must contain exactly 4 bytes")

        seed_value = int.from_bytes(seed, byteorder="big")
        key_value = seed_value ^ self.KEY_MASK

        return key_value.to_bytes(4, byteorder="big")

    def verify_key(self, key):
        """Verifică cheia primită de la tester."""
        if self._seed is None:
            return False

        if self._unlocked:
            return True

        if self._failed_attempts >= self.MAX_ATTEMPTS:
            self._invalidate_if_limit_reached()
            return False

        if not isinstance(key, (bytes, bytearray)) or len(key) != 4:
            self._failed_attempts += 1
            self._invalidate_if_limit_reached()
            return False

        expected_key = self.calculate_key(self._seed)

        if hmac.compare_digest(bytes(key), expected_key):
            self._unlocked = True
            self._seed = None
            self._failed_attempts = 0
            self._sync_state()
            return True

        self._failed_attempts += 1
        self._invalidate_if_limit_reached()
        return False

    def _invalidate_if_limit_reached(self):
        """Invalidează seed-ul după trei încercări greșite."""
        if self._failed_attempts >= self.MAX_ATTEMPTS:
            self._seed = None
            self._unlocked = False
            self._sync_state()

    def reset(self):
        """Resetează complet starea Security Access."""
        self._seed = None
        self._unlocked = False
        self._failed_attempts = 0
        self._sync_state()
