# Snapmaker U1: hardware

What the device tree (`buildroot/board/snapmakeru1/dts/rk3562-snapmaker-u1.dts`),
`lava_io` and `u1-mcu` rely on. Sources:

- **DT**: read from a printer's running device tree (firmware 2.x)
- **SRC**: Snapmaker's published `u1-klipper`, 2.2.0 (`lava/`)
- **SYS**: read from a running printer (partition table, `/sys`, `lsusb`)
- **UPD**: what Snapmaker's updater does with the boards, seen in the
  simulator

## Board

| | | Source |
|---|---|---|
| SoC | RK3562, 4x Cortex-A53, 1 GB RAM (961 MB usable), RK809 PMIC | SYS |
| eMMC | 29 GB, GPT: `uboot`, `boot`, `system` as slots A and B, `misc`, `oem`, `userdata` (`device.toml`) | SYS |
| Panel | 480x320 on the 16-bit MCU bus (ST7796-type commands), backlight on a PWM | DT |
| Touch | Chipsemi tlsc6x, I2C2 0x2e, answers as an FT6236 (`edt-ft5x06`) | DT |
| Wi-Fi | AP6212 (BCM43430A1) on SDIO, `brcmfmac` | DT, SYS |
| RFID | two FM175xx readers on SPI2, chip selects 0 and 1 | DT |
| Camera | GC2053 on MIPI CSI0, I2C4 0x37: behind the image processor (rkcif, rkisp) | DT |
| USB | the heads' hub and the main board's port, both hosts | DT |

Not fitted: Ethernet, PCIe, SD card, audio.

## The five boards

| Board | Chip | Klipper builds it as | Connection | USB id |
|---|---|---|---|---|
| Main | AT32F403A | `stm32f103xe` | UART6 (`/dev/ttyS6`, 921600), and USB for flashing | 1d50:606f |
| Heads 0-3 | AT32F415 | `stm32f105xc` | USB, on an internal hub | 1d50:614e |

In their ROM loader both kinds show up as 2e3c:df11 (USB DFU). Sources: SRC,
UPD.

The heads are told apart by their port on the hub, and the boot lines are
numbered by port, not by head:

| Head | Hub port | Boot line |
|---|---|---|
| 0 | 3 | `HEAD_MCU2_BOOT` |
| 1 | 4 | `HEAD_MCU3_BOOT` |
| 2 | 2 | `HEAD_MCU1_BOOT` |
| 3 | 1 | `HEAD_MCU0_BOOT` |

## Power and boot lines

GPIO numbers as in `/sys/class/gpio`; names as in Snapmaker's `lava_io`,
which Kiln's own has too. Source: DT, SYS.

| Name | GPIO | |
|---|---|---|
| `MAIN_USB_HUB_RESET` | 11 | |
| `MAIN_MCU_POWER` | 16 | |
| `MAIN_MCU_BOOT` | 20 | active low |
| `HEAD_MCU_POWER` | 21 | all four heads |
| `HEAD_MCU0_BOOT` | 98 | active low |
| `HEAD_MCU1_BOOT` | 101 | active low |
| `HEAD_MCU2_BOOT` | 102 | active low |
| `USB_CAM_POWER` | 103 | |
| `HEAD_MCU3_BOOT` | 105 | active low |
| `DYING_GASP` | 109 | input, 24 V present |

`*_BOOT` = 1 runs the board's firmware, 0 keeps it in the ROM loader at its
next power-up.

**The heads stay off for 2 s before they get power again.** On early heads a
quick off and on of their 5 V supply raised it to 24 V and damaged them
(a note in Snapmaker's updater, which waits 2 s; UPD). `S03u1-io`, `u1-mcu`
and Klipper at its start do the same (Snapmaker's Klipper waited 0.2 s:
patch `0108`).
