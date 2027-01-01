# FLSun deltas (T1, V400): network

| | T1 Pro | V400 |
|---|---|---|
| Ethernet | **built in**: an AX88179B USB 3.0 adapter on the Linux board's USB hub, with the RJ45 port on the printer | none on the pad; a USB Ethernet adapter works (RTL8153 or ASIX; not an RTL8152) |
| Wi-Fi | on the Linux board: an **AP6212** (BCM43430) on most boards, an **AIC8800D80** on some; Kiln picks the driver by the SDIO chip it finds | in the pad: an **AP6212** (BCM43430) on SDIO |
| Wi-Fi driver and firmware | AP6212: open source, no FLSun file. AIC8800D80: open driver, the firmware [from your own printer](#the-aic8800d80s-firmware) | open source, no FLSun file |

## Wired

**On the T1:** plug a cable into the printer's Ethernet port. Kiln's
network setup ([docs/network.md](../network.md)) runs it with
NetworkManager: DHCP by default, a static address in
`/data/ad5x/network.conf`.

*Tested on one printer (T1 Pro) with the T1's earlier builds (their own
network scripts); not yet with NetworkManager.*

**On the V400:** plug the adapter into one of the pad's USB ports.
NetworkManager runs it as on the T1: DHCP by default (at start and when
an adapter is plugged in later), a static address in
`/data/ad5x/network.conf`, and wired stays the way out when Wi-Fi is up
on the same network. On the old network way Kiln's own scripts ask for an
address by DHCP on every wired interface instead.

*Tested on one printer (V400) with NetworkManager: an RTL8153 adapter
connected by DHCP at start.*

The pad's kernel (mainline Linux 7.3) has these adapters' drivers built
in:

| Adapter chip | Under Kiln |
|---|---|
| Realtek RTL8152 (USB 2.0, `0bda:8152`, "USB 10/100 LAN") | **not recommended**: it wedges the pad's USB host controller (see below) |
| Realtek RTL8153 / RTL8153B (USB 3.0) | works (RTL8153B: 1000 Mb/s link, DHCP) |
| ASIX AX88179 / AX88179B | works |
| ASIX AX88772 | built in, not tested yet |
| ASIX adapters that show up as CDC NCM (newer chips, `cdc_ncm`) | works |
| other CDC Ethernet / NCM adapters | built in, not tested yet |

An RTL8152 adapter wedges the pad's USB host controller (EHCI), and the
mainboard, the camera and the network stop together. The kernel re-probes
the controller when that happens, and `kiln-net-watchdog` resets an
adapter that stops sending (it pings the gateway every 15 s), but use
another adapter
([hardware.md](../flsunv400/hardware.md#usb-ethernet-and-the-rtl8152)).

The pad also has an RTL8152 of its own with no jack fitted (an empty
"ETHERNET" footprint on the board). It always takes `eth0`, with a new
random MAC address at every start, so an adapter is `eth1`.

*Tested on one printer (V400): an RTL8153B and an ASIX adapter (taken by
`cdc_ncm`); an RTL8152 adapter, which wedged the USB host controller. The
kernel's driver asks for `rtl_nic/rtl8153b-2.fw`, a firmware patch the
image doesn't have; the adapter works without it.*

## Wi-Fi

Join a network on HelixScreen's network page. Kiln saves it so that it
outlives updates:

- **On the T1:** in `/data/ad5x/wpa_supplicant.conf` on the card's data
  partition (`KILNDATA`); NetworkManager joins it from there.
- **On the V400:** in the same file on `KILNDATA`; NetworkManager joins
  it from there (`wpa_supplicant` alone on the old network way). Cards
  from builds before Kiln OS 1.3 kept it in `/kiln/wpa_supplicant.conf`
  on `KILNLOG`; the first start copies it over once.

**On the T1**, to set a network before the first start, put its name and
password in `wifi.conf` on the card's `KILNLOG` partition (FAT, readable
on any computer) after writing the card; Kiln saves it at the next start
and then takes the password out of `wifi.conf` (the file becomes the
empty template again, with a line naming the network it saved). What
happened is in `printer_data/logs/wifi-setup.log`.

**The T1's AP6212 is open source:** the mainline `brcmfmac` driver and the
Linux firmware package. No FLSun file is needed.

### The AIC8800D80's firmware

On a T1 board with an AIC8800D80, Kiln OS has the driver (GPL, from
Radxa's packaging of the AIC8800 SDK FLSun used), but not the firmware the
chip loads at every start: it comes without a licence that allows passing
it on. Without it Wi-Fi stays off and the start log says so; Ethernet
works. To turn Wi-Fi on, copy it from your own printer:

1. Find the folder `aic8800D80` in FLSun's system on the printer
   (`find / -type d -name aic8800D80` over SSH, with the Kiln card out).
2. Copy the whole folder to the top of the card's `KILNLOG` partition
   (FAT, readable on any computer), or over SSH to
   `/data/kiln/vendor/aic8800D80` under Kiln OS.
3. Restart. `kiln-wifi-report` shows what was found.

Never upload these files anywhere. *Not tested: the developer's board has
the AP6212.*

**The V400's Wi-Fi is open source too:** the mainline `brcmfmac` driver,
linux-firmware's BCM43430 firmware (`brcmfmac43430-sdio.bin`,
`.clm_blob`) and linux-firmware's NVRAM for the AP6212 module
(`brcmfmac43430-sdio.AP6212.txt`, linked as
`brcmfmac43430-sdio.flsun,speeder-pad.txt`). No FLSun file is needed
([hardware.md](../flsunv400/hardware.md#flsun-files)). The NVRAM differs
from FLSun's `nvram.txt` only in the TX power and PA calibration values.
The pad's Wi-Fi is weak where the pad sits on the printer, and the driver
runs with `roamoff=1`, because some routers' fast roaming (802.11r)
fails with the firmware's own roaming.

*Tested on one printer (T1 Pro, AP6212): scan, join from HelixScreen, the
saved network after a restart. `wifi.conf` on KILNLOG: not tested yet
with the A/B layout.*

*Tested on one printer (V400): with FLSun's firmware and NVRAM on
earlier builds; with linux-firmware's firmware and AP6212 NVRAM, the
saved network joined, also after an update (about -63 dBm where the
pad sits, about 1 MB/s). Joining a new network from HelixScreen with
it: not tested yet.*

## SSH

User `root`, password `root` (Kiln OS's default); change it with
`passwd`.

**On the T1**, for key login, put your public key in
`/data/ad5x/ssh/authorized_keys` (root's `~/.ssh` is that folder); it is
kept across updates.
