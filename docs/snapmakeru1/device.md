# Snapmaker U1

Generated from `buildroot/board/snapmakeru1/device.toml` by `buildroot/board/common/kiln_device.py page`; edit that file, not this one.

**Experimental.** Kiln OS is in bring-up on this printer: no install files are published for it; each release carries its update file, installed only where the printer's owner turned updates on, and nothing here is for a printer you rely on (`docs/devices.md`, "Status").

| | |
|---|---|
| Device id | `snapmakeru1` |
| Codename | `SnapmakerU1` (os-release `VERSION_CODENAME`) |
| Status | experimental |
| Maintainers | DIEHARDave |
| Klipper host by default | `klippy` (`docs/kiln-host.md`) |
| Platform | `rk3562` (`buildroot/platform/`, `docs/devices.md`) |

## Features

| Feature | | Notes |
|---|---|---|
| `filament.lanes` | yes | one spool per head, with an RFID reader each |
| `filament.ifs` | no |  |
| `filament.runout` | yes | a motion sensor per head |
| `tool.multi` | yes | four heads in docks, each with its own extruder motor and hotend |
| `home.z` | yes | the head's inductance coil; X and Y home on the drivers' stall detection |
| `probe.bed` | yes | an inductance coil in each head |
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
| `motion.drivers` | yes | TMC2240 (X, Y) and TMC2209 (Z, extruders) |
| `motion.current_control` | yes |  |
| `motion.stall_detect` | yes |  |
| `motion.accelerometer` | yes | LIS2DW or SC7A20 on head 0 |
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
| `sound.buzzer` | no |  |
| `power.relay` | no |  |
| `power.button` | no |  |
| `print.power_loss_resume` | no |  |
| `net.ethernet` | no | none on the board; USB adapters work |
| `net.wifi` | yes | AP6212 on SDIO (02d0:a9a6, brcmfmac) |
| `camera` | found at start | the case camera (GC2053 on MIPI, behind the image processor) and USB (UVC) cameras; not tested on a printer yet |
| `os.return_stock` | yes | starts the firmware in the other slot; u1-update install FILE.bin puts Snapmaker's own file there first if it is gone |
| `os.boot_recovery` | no |  |
| `os.extended_memory` | no |  |
| `os.own_bootloader` | no |  |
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
