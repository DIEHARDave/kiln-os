# FLSun deltas (T1, V400): network

| | T1 / T1 Pro | V400 |
|---|---|---|
| Ethernet | **built in**: an AX88179B USB 3.0 adapter on the Linux board's USB hub, with the RJ45 port on the printer | none on the pad; a USB Ethernet adapter works (FLSun's kernel has the RTL8152 driver, the common one in USB 2.0 adapters) |
| Wi-Fi | on the Linux board: an **AP6212** (BCM43430) on most boards, an **AIC8800D80** on some; Kiln picks the driver by the SDIO chip it finds | in the pad: a **BCM43438** on SDIO |
| Wi-Fi driver and firmware | open source, no FLSun file | FLSun's firmware file, copied from the eMMC |

## Wired

**On the T1:** plug a cable into the printer's Ethernet port. Kiln's
network setup ([docs/network.md](../network.md)) runs it with
NetworkManager: DHCP by default, a static address in
`/data/ad5x/network.conf`.

*Tested on one printer (T1 Pro) with the T1's earlier builds (their own
network scripts); not yet with NetworkManager.*

**On the V400:** plug the adapter into one of the pad's USB ports. Kiln
asks for an address by DHCP on every wired interface that appears in the
first 2 minutes after start, and keeps wired as the way out when Wi-Fi is
up on the same network (Wi-Fi's default route gets a higher metric).

Which adapters work depends on the pad's kernel:

| Adapter chip | FLSun's 4.9 kernel (the default) | the optional mainline kernel |
|---|---|---|
| Realtek RTL8152 (USB 2.0) | works | works |
| Realtek RTL8153 / RTL8153B (USB 3.0) | no: link lights, but no network (its driver predates the chip) | works (RTL8153B: 1000 Mb/s link, DHCP) |
| ASIX AX88772, AX88179 / AX88179B | no driver | built in, not tested yet |
| ASIX adapters that show up as CDC NCM (newer chips, `cdc_ncm`) | no driver | works |
| other CDC Ethernet / NCM adapters | no driver | built in, not tested yet |

Nothing can be added to FLSun's 4.9 kernel: it has no source and checks
module versions. The pad also has an RTL8152 of its own with no jack fitted
(an empty "ETHERNET" footprint on the board). It always takes `eth0`, with
a new random MAC address at every start, so an adapter is `eth1`.

*Tested on one printer (V400): an RTL8152 adapter on both kernels, an
RTL8153B and an ASIX adapter (taken by `cdc_ncm`) on the mainline kernel
(the RTL8153B fails on FLSun's). The mainline
kernel's driver asks for `rtl_nic/rtl8153b-2.fw`, a firmware patch the
image doesn't have; the adapter works without it.*

## Wi-Fi

Join a network on HelixScreen's network page. Kiln saves it so that it
outlives updates:

- **On the T1:** in `/data/ad5x/wpa_supplicant.conf` on the card's data
  partition (`KILNDATA`); NetworkManager joins it from there.
- **On the V400:** in `/kiln/wpa_supplicant.conf` on the card's `KILNLOG`
  partition (an update rewrites only a system slot).

**On the T1**, to set a network before the first start, put its name and
password in `wifi.conf` on the card's `KILNLOG` partition (FAT, readable
on any computer) after writing the card; Kiln saves it at the next start
and then takes the password out of `wifi.conf` (the file becomes the
empty template again, with a line naming the network it saved). What
happened is in `printer_data/logs/wifi-setup.log`.

**The T1's Wi-Fi is open source:** the mainline `brcmfmac` driver and the
Linux firmware package for the AP6212; Radxa's packaging of the same
AIC8800 SDK FLSun used, with the same firmware, for the AIC8800. No FLSun
file is needed.

**The V400's Wi-Fi firmware is FLSun's**, copied from the eMMC at install
([hardware.md](../flsunv400/hardware.md#flsun-files)): without it the pad
has no Wi-Fi, and wired still works. The pad's Wi-Fi is weak where the
pad sits on the printer, and some routers' fast roaming (802.11r) needs
`roamoff=1` for the mainline kernel's driver; under FLSun's kernel (the
default) it joins as FLSun's system does.

*Tested on one printer (T1 Pro, AP6212): scan, join from HelixScreen, the
saved network after a restart. The AIC8800: built, not tested yet (the
developer's board has the AP6212). `wifi.conf` on KILNLOG: not tested yet
with the A/B layout.*

*Tested on one printer (V400).*

## SSH

User `root`, password `root` (Kiln OS's default); change it with
`passwd`.

**On the T1**, for key login, put your public key in
`/data/ad5x/ssh/authorized_keys` (root's `~/.ssh` is that folder); it is
kept across updates.
