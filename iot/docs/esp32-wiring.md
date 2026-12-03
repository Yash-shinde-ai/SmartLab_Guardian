# ESP32 DevKit V1 and HLK-LD2410C Wiring

## Hardware assumptions

This guide assumes:

- ESP32 DevKit V1 with 3.3-V digital I/O.
- HLK-LD2410C with UART output.
- 5-V USB power available for the ESP32 board.
- HLK-LD2410C tested and confirmed to support the intended 5-V or 3.3-V supply
  and UART operating mode from its actual labeling and datasheet.

Do not energize the circuit until the sensor module revision and voltage
markings are verified. Do not assume all LD2410 variants use identical pinouts.

## Recommended UART pins

Use ESP32 hardware UART 2 when available:

| ESP32 DevKit V1 pin | HLK-LD2410C pin | Purpose |
|---|---|---|
| GPIO16 (RX2) | TX | Sensor serial transmit to ESP32 receive |
| GPIO17 (TX2) | RX | ESP32 transmit to sensor receive |
| GND | GND | Common ground |
| 5V / VIN | 5V or VCC | Sensor power, only if its module rating permits 5 V |

Alternative 3.3-V supply:

| ESP32 DevKit V1 pin | HLK-LD2410C pin | Purpose |
|---|---|---|
| 3V3 | 3.3V / VCC | Sensor power if documented for 3.3 V |
| GND | GND | Common ground |
| GPIO16 (RX2) | TX | UART receive |
| GPIO17 (TX2) | RX | UART transmit |

The UART is not USB. Do not connect ESP32 USB TX/RX pins to the sensor.

GPIO16 and GPIO17 are selected because they are commonly available UART 2 pins
on ESP32 DevKit V1 boards and do not overlap the USB serial pins. Some DevKit
variants expose GPIO16/17, while others may share or alter header labels.
Verify the silkscreen and schematic for the exact board.

## Voltage levels

- ESP32 GPIO is 3.3-V logic.
- Do not apply 5 V directly to ESP32 GPIO16 or GPIO17.
- The HLK-LD2410C TX line must be measured before connection.
- If the sensor TX output exceeds 3.3 V, use a 2-resistor voltage divider or
  approved level shifter.
- A typical passive divider can divide 5 V to roughly 3.3 V only if the
  sensor and ESP32 impedance and current requirements are appropriate.
- A level shifter is preferred for reliable wiring; the exact divider values
  require the module's actual TX voltage and load characteristics.
- ESP32 TX2 is 3.3 V; verify the LD2410C RX input accepts 3.3-V logic.
- Never use a resistor from ESP32 TX directly to a 5-V-only sensor RX input
  without confirming acceptable logic thresholds.

For an isolated 3.3-V board, both UART lines are typically easiest to operate
within native ESP32 voltage levels. The sensor's actual datasheet remains the
authority for that module revision.

## Grounding and power

- Connect only one common ground system.
- Keep the sensor wiring short and away from Wi-Fi antenna and high-current
  switching conductors.
- Use an external 5-V supply or board 5-V/VIN rail if the sensor current
  exceeds ESP32 3.3-V regulator capability.
- Do not power the sensor from GPIO current.
- Use a common ground when an external supply powers the sensor.
- Add local bulk and decoupling capacitors near the sensor if startup or radar
  frames show brownout behavior.

## Physical mounting

- Mount the sensor behind a stable, non-metal enclosure wall if required.
- Avoid direct mounting against vibrating or moving metal surfaces.
- Do not place the sensor inside a metal enclosure.
- Keep the antenna face clear and document the detection region.
- Mount the ESP32 and sensor away from mains wiring and moving machinery.
- The module should not provide a direct signal that physically controls
  motors, relays, or PC shutdown.

## Optional GPIO output

Some LD2410C configurations or variants may expose an output pin. It is not
required for the initial UART protocol and should not be assumed available.
If used in a future hardware revision:

- confirm the output voltage before wiring;
- use a 3.3-V-safe pin;
- treat it only as a secondary indication, not an authorization signal;
- preserve UART telemetry for engineering and health diagnostics.

## Assembly checklist

1. Verify exact ESP32 and HLK board revisions.
2. Verify sensor VCC, ground, TX, and RX labels.
3. Verify sensor UART baud and command mode.
4. Confirm sensor TX voltage relative to ESP32 3.3-V GPIO.
5. Confirm sensor RX accepts ESP32 3.3-V output.
6. Cross no ESP32 USB pins with sensor UART.
7. Common-ground ESP32 and sensor.
8. Power the ESP32 and sensor from a USB or laboratory supply.
9. Verify UART receives text or frames before enabling Wi-Fi posting.
10. Test with the isolated backend simulator and not a production database.
