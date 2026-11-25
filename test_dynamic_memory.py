from ecu.ecu_simulator import ECUSimulator
from uds.uds_services import UdsServices

ecu = ECUSimulator()

# 1. Definim DID-ul F300 la adresa 0x10000010.
request = UdsServices.dynamically_define_data_identifier_by_memory_address(
    dynamic_did=0xF300,
    address=0x10000010,
    address_length=4,
    memory_size=8,
    memory_size_length=1
)

response = ecu.process_request(request)
print("Define response:", response.hex(" ").upper())

# 2. Citim DID-ul F300.
read_request = UdsServices.read_data_by_identifier(0xF300)
read_response = ecu.process_request(read_request)
print("Read response:", read_response.hex(" ").upper())

# 3. Ștergem definiția DID-ului F300.
clear_request = UdsServices.clear_dynamically_defined_data_identifier(0xF300)
clear_response = ecu.process_request(clear_request)
print("Clear response:", clear_response.hex(" ").upper())

# 4. Încercăm să citim din nou DID-ul șters.
read_after_clear = ecu.process_request(read_request)
print("Read after clear:", read_after_clear.hex(" ").upper())
