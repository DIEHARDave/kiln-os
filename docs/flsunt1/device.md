# FLSUN T1 Pro

Generated from `buildroot/board/flsunt1/device.toml` by `buildroot/board/common/kiln_device.py page`; edit that file, not this one.

**Experimental.** Kiln OS is in bring-up on this printer: each release carries its install files (`docs/flsun/install.md`) and its update file, installed only where the printer's owner turned updates on, and nothing here is for a printer you rely on (`docs/devices.md`, "Status").

| | |
|---|---|
| Device id | `flsunt1` |
| Codename | `FlsunT1` (os-release `VERSION_CODENAME`) |
| Status | experimental |
| Maintainers | DIEHARDave |
| Klipper host by default | `klippy` (`docs/kiln-host.md`) |
| Platform | `rv1126` (`buildroot/platform/`, `docs/devices.md`) |

## Features

| Feature | | Notes |
|---|---|---|
| `filament.lanes` | no |  |
| `filament.ifs` | no |  |
| `filament.runout` | yes | switch on !PE7 |
| `tool.multi` | no |  |
| `home.z` | yes | delta: the three towers home to their top endstops |
| `probe.bed` | yes | pressure-sensor probe in the effector |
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
| `motion.drivers` | yes | 4x TMC5160 on software SPI |
| `motion.current_control` | yes | TMC5160 run current |
| `motion.stall_detect` | no |  |
| `motion.accelerometer` | found at start | ADXL345 on the mainboard's software SPI; only with Kiln's mainboard firmware (kiln-flsun-mcu links its config at start) |
| `motion.belt_measure` | no |  |
| `motion.belt_adjust` | no |  |
| `fan.part` | yes |  |
| `fan.aux` | no |  |
| `fan.exhaust` | no |  |
| `fan.circulation` | no |  |
| `fan.board` | yes |  |
| `light.chamber` | yes | Linux board GPIO 108 |
| `chamber.sensor` | no |  |
| `chamber.heater` | no |  |
| `chamber.filter` | no |  |
| `chamber.door` | no |  |
| `air.quality` | no |  |
| `sound.buzzer` | no |  |
| `power.relay` | yes | hotend heater relay on the mainboard's PD6 |
| `power.button` | no |  |
| `print.power_loss_resume` | yes | Kiln's kiln_resume; a delta's carriages don't hold without power, so the resume homes all towers first |
| `net.ethernet` | no | none on the board; USB adapters (AX88179, RTL8152) work |
| `net.wifi` | yes | AP6212 (brcmfmac) or AIC8800D80 (aic8800 SDIO, with its firmware from the owner: docs/flsun/wifi.md), whichever the board has |
| `camera` | found at start | an add-on USB UVC camera |
| `os.return_stock` | yes | take the card out: FLSun's system on the eMMC starts |
| `os.boot_recovery` | no |  |
| `os.extended_memory` | no |  |
| `os.own_bootloader` | yes | the card carries its own U-Boot (open build); the eMMC's is never written |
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
