# FLSUN V400

Generated from `buildroot/board/flsunv400/device.toml` by `buildroot/board/common/kiln_device.py page`; edit that file, not this one.

**Experimental.** Kiln OS is in bring-up on this printer: each release carries its install files (`docs/flsun/install.md`) and its update file, installed only where the printer's owner turned updates on, and nothing here is for a printer you rely on (`docs/devices.md`, "Status").

| | |
|---|---|
| Device id | `flsunv400` |
| Codename | `FlsunV400` (os-release `VERSION_CODENAME`) |
| Status | experimental |
| Maintainers | DIEHARDave |
| Klipper host by default | `klippy` (`docs/kiln-host.md`) |
| Platform | `a133` (`buildroot/platform/`, `docs/devices.md`) |

## Features

| Feature | | Notes |
|---|---|---|
| `filament.lanes` | no |  |
| `filament.ifs` | no |  |
| `filament.runout` | yes |  |
| `tool.multi` | no |  |
| `home.z` | yes | delta: the three towers home to their top endstops |
| `probe.bed` | yes | level switch on PA11 (inverted), plugged in for calibration only |
| `probe.load_cell` | no |  |
| `probe.eddy` | no |  |
| `probe.tare` | no |  |
| `probe.z_reference` | no |  |
| `probe.tool_offset` | no |  |
| `bed.mesh` | yes |  |
| `z.multi` | no |  |
| `nozzle.clean` | no |  |
| `purge.location` | no |  |
| `safety.nozzle_force` | no |  |
| `bed.plate_detect` | no |  |
| `motion.drivers` | yes | TMC2209 (UART) |
| `motion.current_control` | yes |  |
| `motion.stall_detect` | no |  |
| `motion.accelerometer` | found at start | ADXL345 on its own USB board; only once it runs Kiln's firmware (kiln-flsun-adxl writes its config at start; the prompt and KILN_ADXL flash it) |
| `motion.belt_measure` | no |  |
| `motion.belt_adjust` | no |  |
| `fan.part` | yes |  |
| `fan.aux` | no |  |
| `fan.exhaust` | no |  |
| `fan.circulation` | no |  |
| `fan.board` | yes |  |
| `light.chamber` | yes | LED strip and logo light on the mainboard |
| `chamber.sensor` | no |  |
| `chamber.heater` | no |  |
| `chamber.filter` | no |  |
| `chamber.door` | no |  |
| `air.quality` | no |  |
| `sound.buzzer` | yes | active buzzer on the pad's PL11, and the A133 codec's EAR jack for a speaker; SOUND_SETUP OUTPUT= picks one (M300, BEEP, kiln-v400-beep). The codec is card Codec (sun4i-codec, kernel patches 0017-0021) |
| `power.relay` | no |  |
| `power.button` | no |  |
| `print.power_loss_resume` | yes | Kiln's kiln_resume; a delta's carriages don't hold without power, so the resume homes all towers first |
| `net.ethernet` | no | none on the pad; USB adapters work (RTL8153 and ASIX tested; an RTL8152 lost its transmit under load) |
| `net.wifi` | yes | AP6212 (BCM43430/43438, SDIO): linux-firmware's Cypress firmware and its AP6212 NVRAM; NetworkManager |
| `camera` | found at start | an add-on USB UVC camera (none in the box); found at start and when plugged in or out (probe-features) |
| `os.return_stock` | yes | take the card out: FLSun's system on the eMMC starts |
| `os.boot_recovery` | no |  |
| `os.extended_memory` | no |  |
| `os.own_bootloader` | yes | the card carries its own SPL, TF-A and U-Boot (open build); the eMMC's are never written |
| `display.touch` | yes |  |

## Port stages

| Stage | |
|---|---|
| survey | done |
| kernel | in-progress |
| klipper | in-progress |
| screen | in-progress |
| updates | in-progress |
| plugins | in-progress |
