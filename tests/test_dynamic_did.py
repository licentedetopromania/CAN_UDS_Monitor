from ecu.ecu_simulator import ECUSimulator
from uds.uds_services import UdsServices


def test_dynamic_did_define_read_clear_and_read_after_clear():
    ecu = ECUSimulator()
    dynamic_did = 0xF300

    # Definim DID-ul din zona de memorie a simulatorului.
    define_request = UdsServices.dynamically_define_data_identifier_by_memory_address(
        dynamic_did=dynamic_did,
        address=0x10000010,
        address_length=4,
        memory_size=8,
        memory_size_length=1,
    )

    define_response = ecu.process_request(define_request)

    assert define_response == bytes([0x6C, 0x02, 0xF3, 0x00])
    assert dynamic_did in ecu.dynamic_dids

    # Citim DID-ul definit și verificăm datele efective.
    read_request = UdsServices.read_data_by_identifier(dynamic_did)
    read_response = ecu.process_request(read_request)

    assert read_response == bytes([
        0x62, 0xF3, 0x00,
        0x10, 0x11, 0x12, 0x13,
        0x14, 0x15, 0x16, 0x17,
    ])

    # Ștergem definiția.
    clear_request = UdsServices.clear_dynamically_defined_data_identifier(
        dynamic_did
    )
    clear_response = ecu.process_request(clear_request)

    assert clear_response == bytes([0x6C, 0x03, 0xF3, 0x00])
    assert dynamic_did not in ecu.dynamic_dids

    # Citirea după ștergere trebuie să fie respinsă cu NRC 0x31.
    read_after_clear = ecu.process_request(read_request)

    assert read_after_clear == bytes([0x7F, 0x22, 0x31])
