# CAN_UDS_Monitor

Desktop application for CAN bus monitoring, ECU simulation and UDS diagnostics.

## Features

- CAN bus monitoring and transmission
- UDS diagnostic services
- ECU simulation
- Fuel Pump interlock
- Live data monitoring
- DTC management
- Vehicle catalog integration
- Graphical interface with Light and Dark themes

## Project structure

- can_module/ - CAN communication and monitoring
- uds/ - UDS diagnostic services
- ecu/ - ECU functionality and simulation
- transport/ - communication transport
- gui/ - graphical interface
- vehicle_catalog/ - vehicle definitions
- config/ - configuration
- data/ - application data
- storage/ - local storage
- assets/ - graphical resources
- tests/ - automated tests
- backups/ - local backups
- patch/ - maintenance scripts

## Requirements

- Python 3
- PySide6
- pytest for automated testing
- Optional CAN hardware drivers for physical interfaces

## Installation

Create and activate the virtual environment:

    python3 -m venv .venv_qt_test
    source .venv_qt_test/bin/activate

Install dependencies if requirements.txt is available:

    python3 -m pip install -r requirements.txt

## Launch

    python3 main.py

## Automated tests

    python3 -m pytest -q

## Verification record

Last recorded results:

- 377 automated tests passed
- Fuel Pump interlock verified
- UDS Live Data Worker: 2 tests passed
- Python compilation passed
- GUI startup confirmed
- Main interface navigation confirmed
- Light and Dark theme hover behavior confirmed

Known issue:
A segmentation fault has occasionally occurred after pytest reports
successful completion. Its cause remains under investigation.

## Release preparation

Before release:

- Run the complete test suite.
- Confirm GUI startup.
- Review known issues and optional hardware dependencies.
- Preserve all local modifications.

No Git commit, push, reset or restore is authorized by this document.
