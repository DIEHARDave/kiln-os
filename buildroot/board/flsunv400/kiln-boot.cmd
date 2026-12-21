# SPDX-License-Identifier: GPL-3.0-or-later
# Kiln V400: start this slot's kernel (/boot/kiln-boot.scr in the slot).
#
# boot.scr on the card's boot partition (boot/boot.cmd) chose this slot and
# the kernel and runs this file from the slot, so every release carries its
# own way of starting and an update tries it together with the new rootfs.
# boot.scr sets:
#   devnum      the card's mmc device
#   kiln_boot   the slot (a or b), kiln_part its partition, kiln_root its
#               /dev name
#   kiln_kboot  the kernel: flsun (FLSun's 4.9 kernel in flsun/ on the boot
#               partition) or mainline (this slot's /boot/Image)
#   kiln_guard  1 while the slot or the kernel is on trial
# and has set the PLLs the FLSun kernel needs. This returns only when it
# could not start a kernel; boot.scr then starts the FLSun kernel itself.
#
# Trial starts are guarded by the SoC watchdog (sun6i layout at 0x030090a0:
# CTRL +0x10, CFG +0x14, MODE +0x18): armed here with its longest time,
# 16 s, to reset the whole system, and kept alive by S00kiln-boot-wdt until
# start-up has finished (S99kiln-slot). A kernel or a start-up that hangs is
# reset and counts as a failed start (boot.scr: two, then back).
# kiln_guard=1 on the kernel command line tells S00kiln-boot-wdt. The FLSun
# kernel reaches init about 6 s after booti, the mainline kernel about 3 s.
if test "${kiln_guard}" = 1; then
	setenv kiln_wdt "mw.l 0x030090b4 1; mw.l 0x030090b8 0xb0; mw.l 0x030090b0 0x14af; mw.l 0x030090b8 0xb1"
	setenv kiln_gargs kiln_guard=1
	echo "Kiln V400: start on trial: watchdog armed"
else
	setenv kiln_wdt "true"
	setenv kiln_gargs
fi
if test "${kiln_kboot}" = mainline; then
	if ext4load mmc ${devnum}:${kiln_part} ${kernel_addr_r} /boot/Image && ext4load mmc ${devnum}:${kiln_part} ${fdt_addr_r} /boot/sun50i-a133-flsun-speeder-pad.dtb; then
		echo "Kiln V400: mainline kernel, slot ${kiln_boot}"
		fdt addr ${fdt_addr_r}
		fdt resize
		# BL31 (TF-A) lives here
		fdt rsvmem add 0x48000000 0x1000000
		setenv bootargs console=ttyS0,115200 root=${kiln_root} rootwait panic=10 init=/sbin/init cma=32M kiln_script=slot ${kiln_gargs}
		run kiln_wdt
		booti ${kernel_addr_r} - ${fdt_addr_r}
		mw.l 0x030090b8 0
	fi
	echo "Kiln V400: no mainline kernel in slot ${kiln_boot}: starting the FLSun kernel"
fi
if load mmc ${devnum}:1 ${kernel_addr_r} flsun/Image && load mmc ${devnum}:1 ${fdt_addr_r} flsun/sun50iw10p1.dtb; then
	echo "Kiln V400: FLSun kernel, slot ${kiln_boot}"
	fdt addr ${fdt_addr_r}
	fdt resize 8192
	# The SD slot fails tuning at FLSun's 100 MHz with UHS modes: cap it at
	# 50 MHz high speed
	fdt set /soc@03000000/sdmmc@04020000 max-frequency <0x2faf080>
	fdt rm /soc@03000000/sdmmc@04020000 sd-uhs-sdr50
	fdt rm /soc@03000000/sdmmc@04020000 sd-uhs-ddr50
	fdt rm /soc@03000000/sdmmc@04020000 sd-uhs-sdr104
	setenv bootargs console=ttyS0,115200 root=${kiln_root} rootwait panic=10 init=/sbin/init loglevel=8 partitions=boot-resource@mmcblk0p1:env@mmcblk0p2:env-redund@mmcblk0p3:boot@mmcblk0p4:rootfs@mmcblk0p5:rootfs_b@mmcblk0p6:private@mmcblk0p7:data@mmcblk0p8:UDISK@mmcblk0p9 cma=32M gpt=1 androidboot.hardware=sun50iw10p1 boot_type=2 kiln_script=slot ${kiln_gargs}
	run kiln_wdt
	booti ${kernel_addr_r} - ${fdt_addr_r}
	mw.l 0x030090b8 0
fi
echo "Kiln V400: slot ${kiln_boot}: could not start a kernel"
