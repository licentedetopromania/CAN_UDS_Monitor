"""
Optional OEM UDS Security Access key provider.

Implement calculate_key() using the algorithm documented by the ECU
manufacturer, then set PROVIDER_CONFIGURED = True.

Do not enable this provider with a guessed or generic algorithm.
"""

PROVIDER_CONFIGURED = False


def calculate_key(seed: bytes, level: int) -> bytes:
    """
    Calculate the OEM Security Access key.

    Args:
        seed: Raw ECU seed bytes.
        level: UDS Security Access key subfunction.

    Returns:
        Key as bytes.

    Replace this implementation with the OEM-documented algorithm.
    """
    raise NotImplementedError(
        "Configure the OEM Security Access algorithm first."
    )
