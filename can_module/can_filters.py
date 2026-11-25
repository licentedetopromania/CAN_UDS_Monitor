
class CANFilterManager:
    """Gestionează filtrele hardware și software pentru magistrala CAN."""

    def __init__(self):
        self.filters = []

    @staticmethod
    def validate_filter(can_id, can_mask, extended=None):
        """Validează parametrii unui filtru CAN."""

        if not isinstance(can_id, int) or isinstance(can_id, bool):
            raise TypeError("CAN ID trebuie să fie număr întreg.")

        if not isinstance(can_mask, int) or isinstance(can_mask, bool):
            raise TypeError("CAN mask trebuie să fie număr întreg.")

        if can_id < 0 or can_mask < 0:
            raise ValueError("CAN ID și CAN mask nu pot fi negative.")

        if extended is not None and not isinstance(extended, bool):
            raise TypeError("extended trebuie să fie True, False sau None.")

        max_id = 0x1FFFFFFF if extended is True else 0x7FF

        if can_id > max_id or can_mask > max_id:
            raise ValueError("CAN ID sau CAN mask depășește limita formatului.")

    def add_filter(self, can_id, can_mask=None, extended=None):
        """Adaugă un filtru CAN."""

        if can_mask is None:
            can_mask = 0x1FFFFFFF if extended is True else 0x7FF

        self.validate_filter(can_id, can_mask, extended)

        new_filter = {
            "can_id": can_id,
            "can_mask": can_mask,
        }

        if extended is not None:
            new_filter["extended"] = extended

        if new_filter not in self.filters:
            self.filters.append(new_filter)

        return new_filter.copy()

    def remove_filter(self, can_id, can_mask=None, extended=None):
        """Elimină un filtru CAN."""

        if can_mask is None:
            can_mask = 0x1FFFFFFF if extended is True else 0x7FF

        self.validate_filter(can_id, can_mask, extended)

        target = {
            "can_id": can_id,
            "can_mask": can_mask,
        }

        if extended is not None:
            target["extended"] = extended

        if target in self.filters:
            self.filters.remove(target)
            return True

        return False

    def clear_filters(self):
        """Elimină toate filtrele."""
        self.filters.clear()

    def get_filters(self):
        """Returnează o copie a filtrelor configurate."""
        return [item.copy() for item in self.filters]

    def apply_hardware_filters(self, bus):
        """Aplică filtrele hardware, dacă magistrala le suportă."""

        if bus is None:
            raise ValueError("Magistrala CAN nu este disponibilă.")

        if not hasattr(bus, "set_filters"):
            return False

        try:
            bus.set_filters(self.get_filters() or None)
            return True
        except NotImplementedError:
            return False

    def matches(self, message):
        """Verifică dacă un mesaj corespunde filtrelor software."""

        if not self.filters:
            return True

        for current_filter in self.filters:
            can_id = current_filter["can_id"]
            can_mask = current_filter["can_mask"]

            if (message.arbitration_id & can_mask) != (
                can_id & can_mask
            ):
                continue

            if "extended" in current_filter:
                if message.is_extended_id != current_filter["extended"]:
                    continue

            return True

        return False
