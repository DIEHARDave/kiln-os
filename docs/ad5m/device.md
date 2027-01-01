# Flashforge Adventurer 5M / 5M Pro

Generated from `buildroot/board/ad5m/device.toml` by `buildroot/board/common/kiln_device.py page`; edit that file, not this one.

**Experimental.** Kiln OS is in bring-up on this printer: each release carries its install files (`docs/ad5m/README.md`) and its update file, installed only where the printer's owner turned updates on, and nothing here is for a printer you rely on (`docs/devices.md`, "Status").

| | |
|---|---|
| Device id | `ad5m` |
| Codename | `AD5M` (os-release `VERSION_CODENAME`) |
| Status | experimental |
| Maintainers | DIEHARDave |
| Klipper host by default | `klippy` (`docs/kiln-host.md`) |
| Platform | `r528` (`buildroot/platform/`, `docs/devices.md`) |

## Features

| Feature | | Notes |
|---|---|---|
| `filament.lanes` | no |  |
| `filament.ifs` | no |  |
| `filament.runout` | yes | switch on !PB14 |
| `tool.multi` | no |  |
| `home.z` | yes | the bed homes down, away from the nozzle, to a switch |
| `probe.bed` | yes |  |
| `probe.load_cell` | yes | load cells under the bed, read and tared through the mainboard's Klipper firmware (ad5m_weight) |
| `probe.eddy` | no |  |
| `probe.tare` | yes |  |
| `probe.z_reference` | no |  |
| `probe.tool_offset` | no |  |
| `bed.mesh` | yes |  |
| `z.multi` | no |  |
| `nozzle.clean` | no |  |
| `purge.location` | no |  |
| `safety.nozzle_force` | no |  |
| `bed.plate_detect` | no |  |
| `motion.drivers` | yes | 4x TMC2209 on UART |
| `motion.current_control` | yes |  |
| `motion.stall_detect` | no |  |
| `motion.accelerometer` | no |  |
| `motion.belt_measure` | no |  |
| `motion.belt_adjust` | no |  |
| `fan.part` | yes |  |
| `fan.aux` | no |  |
| `fan.exhaust` | no |  |
| `fan.circulation` | no |  |
| `fan.board` | yes |  |
| `light.chamber` | yes |  |
| `chamber.sensor` | no |  |
| `chamber.heater` | no |  |
| `chamber.filter` | no |  |
| `chamber.door` | no |  |
| `air.quality` | no |  |
| `sound.buzzer` | yes | buzzer on PWM channel 6 (pwmchip0/pwm6), as Flashforge's firmwareExe uses it: [kiln_sound] (M300, chimes, MIDI) and HelixScreen's sounds (docs/sound.md) |
| `power.relay` | no |  |
| `power.button` | no |  |
| `print.power_loss_resume` | no |  |
| `net.ethernet` | yes |  |
| `net.wifi` | no | RTL8821CU; not tried under Kiln |
| `camera` | found at start | a USB UVC camera |
| `os.return_stock` | no |  |
| `os.boot_recovery` | no |  |
| `os.extended_memory` | no |  |
| `os.own_bootloader` | no |  |
| `display.touch` | yes |  |

## Port stages

| Stage | |
|---|---|
| survey | done |
| kernel | not-started |
| klipper | in-progress |
| screen | in-progress |
| updates | in-progress |
| plugins | not-started |
