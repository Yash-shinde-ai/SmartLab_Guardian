# ESP32 and HLK-LD2410C Hardware Simulator

This standalone script sends synthetic sensor metadata to HTTP endpoints. It
does not run the FastAPI application and does not contain backend or firmware
code.

## Requirements

`httpx` is already available in the repository virtual environment.
No simulator-specific requirements file is needed.

## Safety

- The simulator never executes an OS shutdown command.
- The simulator never calls a shutdown endpoint.
- The simulator never enables shutdown flags.
- The simulator uses placeholder device and sensor identities.
- No real credentials or Wi-Fi secrets belong in this directory.
- These scenarios are not evidence that a real sensor is authorized for shutdown.

## Usage

```powershell
python iot/simulator/simulate_esp32.py --help
python iot/simulator/simulate_esp32.py --scenario presence
python iot/simulator/simulate_esp32.py --scenario absence --base-url http://127.0.0.1:8000
python iot/simulator/simulate_esp32.py --scenario network-disconnection --disconnect-gap 20
python iot/simulator/simulate_esp32.py --scenario network-reconnection
python iot/simulator/simulate_esp32.py --scenario malformed
python iot/simulator/simulate_esp32.py --scenario duplicate
python iot/simulator/simulate_esp32.py --scenario replayed
python iot/simulator/simulate_esp32.py --scenario stale
```

For deterministic timestamps, set:

```powershell
$env:SMARTLAB_IOT_SIMULATOR_FIXED_TIME="1764736500"
python iot/simulator/simulate_esp32.py --scenario replayed
Remove-Item Env:SMARTLAB_IOT_SIMULATOR_FIXED_TIME
```

## Scenarios

| Scenario | Behavior |
|---|---|
| `presence` | Sends one fresh `PRESENT` reading |
| `absence` | Sends one fresh `ABSENT` reading |
| `network-disconnection` | Prints a disconnection interval and sends no request during the gap |
| `network-reconnection` | Sends a buffered reading first, then a copy with `replayed: true` |
| `malformed` | Sends missing-field, invalid-timestamp, and out-of-range diagnostic payloads |
| `duplicate` | Sends the same event ID twice |
| `replayed` | Sends a replay payload inside the 120-second freshness window |
| `stale` | Sends a valid payload timestamp older than 120 seconds |

Each HTTP request is printed as structured JSON containing scenario, endpoint,
status code, and response body.
