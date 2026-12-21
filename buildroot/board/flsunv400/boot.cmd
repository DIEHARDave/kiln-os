# SPDX-License-Identifier: GPL-3.0-or-later
echo "Kiln V400: boot script 2"
# The card's boot script (boot.scr on the boot partition, KILNBOOT). Since
# v19 starting takes two scripts:
#   boot.scr (this file): sets up a new card, chooses the rootfs slot and
#     the kernel (each tried at most twice after a change), then hands over
#     to the chosen slot's own script. Updates (kiln-v400-update) do not
#     change it; kiln-v400-bootscript installs a newer one (the old one is
#     kept as boot/boot.scr, which U-Boot runs if boot.scr fails).
#   /boot/kiln-boot.scr in each slot (boot/kiln-boot.cmd): starts that
#     slot's kernel. Every release carries its own, so an update tries it
#     together with the new rootfs.
# A slot without /boot/kiln-boot.scr (v18 and older), or one whose script
# could not start a kernel, starts with the steps at the end of this file.
# The "boot script N" line above is this file's version
# (kiln-v400-bootscript reads it).
#
# The SPL sets the AXP806 LDOs (CONFIG_AXP806_SPEEDER_PAD_LDOS).
# Start the PLLs at the values FLSun boot0 leaves. When the FLSun kernel
# enables them itself they miss its 5 ms lock wait and the codec probe panics.
mw.l 0x03001028 0xa9003100
mw.l 0x03001030 0xa8002301
mw.l 0x03001040 0xa8002003
mw.l 0x03001048 0xa8006203
mw.l 0x03001050 0xa8003701
mw.l 0x03001058 0xa8002301
mw.l 0x03001060 0xa9002401
mw.l 0x03001068 0xa8003101
mw.l 0x03001078 0xa9042701
# The FLSun kernel, device tree and Wi-Fi firmware are not in the Kiln
# image. The USB installer copies them from the pad's own eMMC into flsun/
# on this partition. A card written straight from the image on a computer
# has no flsun/ yet: on its first start this script copies the same files
# itself (as installer/flsun-extract.py does). The eMMC is only read.
#   Image            eMMC partition 'boot': Android boot image, kernel one
#                    page in ('ANDROID!' header: kernel size at 8, page
#                    size at 0x24)
#   sun50iw10p1.dtb  the 'dtb' item of the boot package (toc1,
#                    'sunxi-package') at 12 MiB of the eMMC
#   fw_bcm43438a1.bin, nvram.txt  /lib/firmware on the eMMC's 'rootfs'
if test -e mmc ${devnum}:1 flsun/Image && test -e mmc ${devnum}:1 flsun/sun50iw10p1.dtb; then
	echo "Kiln V400: kernel and device tree from flsun/"
else
	echo "Kiln V400: first start: copying the FLSun kernel, device tree and Wi-Fi firmware from the eMMC"
	if test ${devnum} = 0; then
		setenv kiln_emmc 1
	else
		setenv kiln_emmc 0
	fi
	setenv kiln_buf 0x44000000
	setenv kiln_ok
	test -e mmc ${devnum}:1 flsun || fatmkdir mmc ${devnum}:1 flsun
	# kernel
	if part start mmc ${kiln_emmc} boot kiln_bs && mmc dev ${kiln_emmc} && mmc read ${kiln_buf} ${kiln_bs} 8 && itest.l *${kiln_buf} == 0x52444e41; then
		setexpr kiln_a ${kiln_buf} + 8
		setexpr.l kiln_ksize *${kiln_a}
		setexpr kiln_a ${kiln_buf} + 0x24
		setexpr.l kiln_page *${kiln_a}
		setexpr kiln_ks ${kiln_page} / 0x200
		setexpr kiln_ks ${kiln_bs} + ${kiln_ks}
		setexpr kiln_kn ${kiln_ksize} + 0x1ff
		setexpr kiln_kn ${kiln_kn} / 0x200
		setexpr kiln_a ${kernel_addr_r} + 0x38
		if itest ${kiln_ksize} > 0 && itest ${kiln_ksize} < 0x4000000 && mmc read ${kernel_addr_r} ${kiln_ks} ${kiln_kn} && itest.l *${kiln_a} == 0x644d5241; then
			setenv kiln_ok k
		fi
	fi
	# device tree
	setenv kiln_dtb
	if test -n "${kiln_ok}" && mmc read ${kiln_buf} 0x6000 0x2020 && itest.l *${kiln_buf} == 0x786e7573; then
		setexpr kiln_a ${kiln_buf} + 0x20
		setexpr.l kiln_nr *${kiln_a}
		setenv kiln_i 0
		while itest ${kiln_i} < ${kiln_nr} && itest ${kiln_i} < 0x20; do
			setexpr kiln_e ${kiln_i} * 0x170
			setexpr kiln_e ${kiln_e} + 0x40
			setexpr kiln_e ${kiln_e} + ${kiln_buf}
			if itest.l *${kiln_e} == 0x00627464; then
				setexpr kiln_a ${kiln_e} + 0x40
				setexpr.l kiln_a *${kiln_a}
				setexpr kiln_dtb ${kiln_buf} + ${kiln_a}
			fi
			setexpr kiln_i ${kiln_i} + 1
		done
	fi
	mmc dev ${devnum}
	if test -n "${kiln_dtb}" && fdt addr ${kiln_dtb} && fdt header get kiln_dsize totalsize; then
		if fatwrite mmc ${devnum}:1 ${kernel_addr_r} flsun/Image ${kiln_ksize} && fatwrite mmc ${devnum}:1 ${kiln_dtb} flsun/sun50iw10p1.dtb ${kiln_dsize}; then
			setenv kiln_ok kd
		fi
	fi
	if test "${kiln_ok}" != kd; then
		echo "Kiln V400: could not read the kernel and device tree from the eMMC."
		echo "Install with the Kiln USB stick (update.bin) from the stock system."
		exit
	fi
	# Wi-Fi firmware (Kiln still starts without it, with no Wi-Fi)
	part number mmc ${kiln_emmc} rootfs kiln_rp || setenv kiln_rp 5
	for f in fw_bcm43438a1.bin nvram.txt; do
		if ext4load mmc ${kiln_emmc}:${kiln_rp} ${kiln_buf} /lib/firmware/${f}; then
			fatwrite mmc ${devnum}:1 ${kiln_buf} flsun/${f} ${filesize}
		else
			echo "Kiln V400: no /lib/firmware/${f} on the eMMC: no Wi-Fi"
		fi
	done
	echo "Kiln V400: FLSun files copied to flsun/"
fi
# Rootfs slot: A (p5) or B (p6). kiln-slot.txt on this partition says which
# (kiln_slot). An update (kiln-v400-update) writes the other slot and sets
# kiln_try: that slot is started at most twice; S99kiln-slot makes it
# kiln_slot once it has started. After two starts that never got there
# (a kernel panic restarts after 10 s: panic=10; a start that hangs is
# reset by the watchdog, armed by the slot's kiln-boot.scr: kiln_guard),
# this goes back to kiln_slot and records kiln_failed.
setenv kiln_guard
setenv kiln_slot a
setenv kiln_try
setenv kiln_tries 0
setenv kiln_failed
if load mmc ${devnum}:1 ${scriptaddr} kiln-slot.txt; then
	env import -t ${scriptaddr} ${filesize}
fi
setenv kiln_boot ${kiln_slot}
if test -n "${kiln_try}"; then
	if test ${kiln_tries} -lt 2; then
		setexpr kiln_tries ${kiln_tries} + 1
		setenv kiln_boot ${kiln_try}
		setenv kiln_guard 1
		echo "Kiln V400: trying slot ${kiln_try} (start ${kiln_tries} of 2)"
	else
		echo "Kiln V400: slot ${kiln_try} did not start twice: back to slot ${kiln_slot}"
		setenv kiln_failed ${kiln_try}
		setenv kiln_try
		setenv kiln_tries 0
	fi
	if env export -t ${scriptaddr} kiln_slot kiln_try kiln_tries kiln_failed; then
		fatwrite mmc ${devnum}:1 ${scriptaddr} kiln-slot.txt ${filesize}
	fi
fi
if test "${kiln_boot}" = b; then
	setenv kiln_root /dev/mmcblk0p6
	setenv kiln_part 6
else
	setenv kiln_root /dev/mmcblk0p5
	setenv kiln_part 5
fi
echo "Kiln V400: slot ${kiln_boot}, root ${kiln_root}"
# Kernel: flsun (the FLSun 4.9 kernel above) or mainline (Image and device
# tree in the slot's /boot, with the matching modules in the same rootfs).
# kiln-kernel.txt on this partition says which (kiln_kernel). Switching
# (kiln-v400-kernel) sets kiln_ktry: that kernel is started at most twice;
# S99kiln-slot makes it kiln_kernel once start-up has finished, else this
# goes back to kiln_kernel and records kiln_kfailed. A slot without the
# mainline files starts the FLSun kernel.
setenv kiln_kernel flsun
setenv kiln_ktry
setenv kiln_ktries 0
setenv kiln_kfailed
if test -e mmc ${devnum}:1 kiln-kernel.txt && load mmc ${devnum}:1 ${scriptaddr} kiln-kernel.txt; then
	env import -t ${scriptaddr} ${filesize}
fi
setenv kiln_kboot ${kiln_kernel}
if test -n "${kiln_ktry}"; then
	if test ${kiln_ktries} -lt 2; then
		setexpr kiln_ktries ${kiln_ktries} + 1
		setenv kiln_kboot ${kiln_ktry}
		setenv kiln_guard 1
		echo "Kiln V400: trying the ${kiln_ktry} kernel (start ${kiln_ktries} of 2)"
	else
		echo "Kiln V400: the ${kiln_ktry} kernel did not start twice: back to ${kiln_kernel}"
		setenv kiln_kfailed ${kiln_ktry}
		setenv kiln_ktry
		setenv kiln_ktries 0
	fi
	if env export -t ${scriptaddr} kiln_kernel kiln_ktry kiln_ktries kiln_kfailed; then
		fatwrite mmc ${devnum}:1 ${scriptaddr} kiln-kernel.txt ${filesize}
	fi
fi
# Hand over to the slot's own boot script. It gets devnum, kiln_boot,
# kiln_part, kiln_root, kiln_kboot and kiln_guard (1 while the slot or the
# kernel is on trial) and returns only if it could not start a kernel.
# Loaded 1 MiB above scriptaddr (U-Boot runs this script from a copy, but
# kiln-slot.txt and kiln-kernel.txt were loaded at scriptaddr).
setexpr kiln_saddr ${scriptaddr} + 0x100000
if test -e mmc ${devnum}:${kiln_part} /boot/kiln-boot.scr && ext4load mmc ${devnum}:${kiln_part} ${kiln_saddr} /boot/kiln-boot.scr; then
	source ${kiln_saddr}
	echo "Kiln V400: kiln-boot.scr of slot ${kiln_boot} started no kernel: starting the FLSun kernel here"
	setenv kiln_kboot flsun
fi
# Built-in start: slots without kiln-boot.scr (v18 and older), and the
# fallback when the slot's script starts no kernel. No watchdog here: those
# slots do not keep it alive.
if test "${kiln_kboot}" = mainline; then
	if ext4load mmc ${devnum}:${kiln_part} ${kernel_addr_r} /boot/Image && ext4load mmc ${devnum}:${kiln_part} ${fdt_addr_r} /boot/sun50i-a133-flsun-speeder-pad.dtb; then
		echo "Kiln V400: mainline kernel from slot ${kiln_boot}"
		fdt addr ${fdt_addr_r}
		fdt resize
		# BL31 (TF-A) lives here
		fdt rsvmem add 0x48000000 0x1000000
		setenv bootargs console=ttyS0,115200 root=${kiln_root} rootwait panic=10 init=/sbin/init cma=32M kiln_script=builtin
		booti ${kernel_addr_r} - ${fdt_addr_r}
	fi
	echo "Kiln V400: no mainline kernel in slot ${kiln_boot}: starting the FLSun kernel"
fi
load mmc ${devnum}:1 ${kernel_addr_r} flsun/Image
load mmc ${devnum}:1 ${fdt_addr_r} flsun/sun50iw10p1.dtb
fdt addr ${fdt_addr_r}
fdt resize 8192
# The SD slot fails tuning at FLSun's 100 MHz with UHS modes: cap it at
# 50 MHz high speed
fdt set /soc@03000000/sdmmc@04020000 max-frequency <0x2faf080>
fdt rm /soc@03000000/sdmmc@04020000 sd-uhs-sdr50
fdt rm /soc@03000000/sdmmc@04020000 sd-uhs-ddr50
fdt rm /soc@03000000/sdmmc@04020000 sd-uhs-sdr104
setenv bootargs console=ttyS0,115200 root=${kiln_root} rootwait panic=10 init=/sbin/init loglevel=8 partitions=boot-resource@mmcblk0p1:env@mmcblk0p2:env-redund@mmcblk0p3:boot@mmcblk0p4:rootfs@mmcblk0p5:rootfs_b@mmcblk0p6:private@mmcblk0p7:data@mmcblk0p8:UDISK@mmcblk0p9 cma=32M gpt=1 androidboot.hardware=sun50iw10p1 boot_type=2 kiln_script=builtin
booti ${kernel_addr_r} - ${fdt_addr_r}
