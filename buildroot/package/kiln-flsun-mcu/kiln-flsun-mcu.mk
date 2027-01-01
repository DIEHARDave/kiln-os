################################################################################
#
# kiln-flsun-mcu
#
################################################################################

# The FLSun mainboard's Klipper firmware (the T1 / T1 Pro's, also in the
# V400): check it at boot, flash it, put FLSun's stock firmware back from
# the printer's own backup, and keep a copy of this tool and the backups
# on the eMMC system (kiln-flsun-mcu install-emmc) so the stock firmware
# can go back without the card.
#
# Named kiln-t1-mcu before it served the V400 too: /usr/bin/kiln-t1-mcu,
# /usr/lib/kiln-t1-mcu and Klipper's [kiln_t1_mcu] stay as links and an
# alias. The files it keeps (/data/ad5x/t1-mcu.conf and .json,
# /run/kiln/t1-mcu.cfg, the eMMC copy in /opt/kiln-t1-mcu) keep their
# names, so a printer updated from an earlier build goes on as it was.
#
# mcu/ and tools/t1_spi_flash.py, tools/t1_sd_card.py come from
# deltakit-klipper (DIEHARDave/deltakit-klipper, GPL-3.0), unchanged.
# Nothing in it is prebuilt: the mainboard's Klipper (mcu/firmware) is
# built here from the same Klipper source as the host (klipper.mk's,
# patched), with flsun-mainboard.config (STM32F103, app at 0x08007000
# after FLSun's MKS bootloader, USART3 250000), with Buildroot's ARM GNU
# toolchain (arm-none-eabi). The regular T1's mainboard has no bootloader
# and is not supported: the tool refuses it, and deltakit-klipper's flasher
# for it (t1_flash.py, mcu/t1_nobl) is not included.
KILN_FLSUN_MCU_SITE = $(BR2_EXTERNAL_AD5X_PATH)/package/kiln-flsun-mcu/src
KILN_FLSUN_MCU_SITE_METHOD = local
KILN_FLSUN_MCU_LICENSE = GPL-3.0-or-later
KILN_FLSUN_MCU_DEPENDENCIES = klipper python3 host-arm-gnu-toolchain host-python3

KILN_FLSUN_MCU_ARM = $(HOST_DIR)/bin/arm-none-eabi-
KILN_FLSUN_MCU_KSRC = $(@D)/klipper-mcu
KILN_FLSUN_MCU_OUT = $(@D)/klipper-mcu-out

# The mainboard's Klipper: a copy of the host's Klipper tree (the MCU
# build writes klippy/.version into it), built out of tree with
# flsun-mainboard.config; the result in mcu/firmware as the tool reads it
# (klipper.bin, klipper.dict, their SHA256SUMS, and the config used)
define KILN_FLSUN_MCU_BUILD_FIRMWARE
	rm -rf $(KILN_FLSUN_MCU_KSRC) $(KILN_FLSUN_MCU_OUT)
	cp -a $(KLIPPER_DIR) $(KILN_FLSUN_MCU_KSRC)
	rm -rf $(KILN_FLSUN_MCU_KSRC)/out
	echo "$(KLIPPER_DESCRIBE)-kiln" > $(KILN_FLSUN_MCU_KSRC)/klippy/.version
	# Klipper stamps the build time and host into the version of a tree
	# that isn't a git checkout; with klippy/.version it is a known
	# version, so the copy takes it as one and the build is reproducible
	$(HOST_DIR)/bin/python3 -c 'import sys; p = sys.argv[1]; s = open(p).read(); \
		o = "        cleanbuild = False\n        version = file_version()"; \
		assert o in s, p; open(p, "w").write(s.replace(o, o.split("\n")[1]))' \
		$(KILN_FLSUN_MCU_KSRC)/scripts/buildcommands.py
	mkdir -p $(KILN_FLSUN_MCU_OUT)
	cp $(KILN_FLSUN_MCU_PKGDIR)/flsun-mainboard.config $(KILN_FLSUN_MCU_OUT)/config
	$(TARGET_MAKE_ENV) $(MAKE1) -C $(KILN_FLSUN_MCU_KSRC) PYTHON=$(HOST_DIR)/bin/python3 \
		KCONFIG_CONFIG=$(KILN_FLSUN_MCU_OUT)/config OUT=$(KILN_FLSUN_MCU_OUT)/ \
		CROSS_PREFIX=$(KILN_FLSUN_MCU_ARM) olddefconfig
	$(TARGET_MAKE_ENV) $(MAKE) -C $(KILN_FLSUN_MCU_KSRC) PYTHON=$(HOST_DIR)/bin/python3 \
		KCONFIG_CONFIG=$(KILN_FLSUN_MCU_OUT)/config OUT=$(KILN_FLSUN_MCU_OUT)/ \
		CROSS_PREFIX=$(KILN_FLSUN_MCU_ARM)
	# FLSun's MKS bootloader starts the app at 0x08007000 and FLSun's
	# mainboard talks on USART3 at 250000: a config that lost them would
	# make a firmware that never answers
	grep -qx 'CONFIG_MACH_STM32F103=y' $(KILN_FLSUN_MCU_OUT)/config
	grep -qx 'CONFIG_FLASH_APPLICATION_ADDRESS=0x8007000' $(KILN_FLSUN_MCU_OUT)/config
	grep -qx 'CONFIG_STM32_SERIAL_USART3=y' $(KILN_FLSUN_MCU_OUT)/config
	grep -qx 'CONFIG_SERIAL_BAUD=250000' $(KILN_FLSUN_MCU_OUT)/config
	mkdir -p $(@D)/mcu/firmware
	cp $(KILN_FLSUN_MCU_OUT)/klipper.bin $(KILN_FLSUN_MCU_OUT)/klipper.dict $(@D)/mcu/firmware/
	cp $(KILN_FLSUN_MCU_OUT)/config $(@D)/mcu/firmware/klipper.config
	cd $(@D)/mcu/firmware && sha256sum klipper.bin klipper.dict > SHA256SUMS
endef

# Klipper's spi_flash (the T1 Pro's mainboard flashes from its own microSD)
# loads fatfs.so, which it would build with gcc on first use; the printer
# has none, so it is built here from Klipper's sources (klipper.mk doesn't
# install scripts/ or lib/: only the T1 uses them)
# The FLSUN V400's accelerometer board (kiln-flsun-adxl): the same Klipper
# for its USB board (flsun-adxl.config), and the RAM flasher and jump shim
# that put it there in place (mcu/adxl). kiln_flsun_adxl.py has the
# addresses: ramflash at 0x20005200 with its ops at +0xD0, the shim at
# 0x08001538.
KILN_FLSUN_MCU_ADXL_OUT = $(@D)/klipper-adxl-out
define KILN_FLSUN_MCU_BUILD_ADXL
	rm -rf $(KILN_FLSUN_MCU_ADXL_OUT)
	mkdir -p $(KILN_FLSUN_MCU_ADXL_OUT)
	cp $(KILN_FLSUN_MCU_PKGDIR)/flsun-adxl.config $(KILN_FLSUN_MCU_ADXL_OUT)/config
	$(TARGET_MAKE_ENV) $(MAKE1) -C $(KILN_FLSUN_MCU_KSRC) PYTHON=$(HOST_DIR)/bin/python3 \
		KCONFIG_CONFIG=$(KILN_FLSUN_MCU_ADXL_OUT)/config OUT=$(KILN_FLSUN_MCU_ADXL_OUT)/ \
		CROSS_PREFIX=$(KILN_FLSUN_MCU_ARM) olddefconfig
	$(TARGET_MAKE_ENV) $(MAKE) -C $(KILN_FLSUN_MCU_KSRC) PYTHON=$(HOST_DIR)/bin/python3 \
		KCONFIG_CONFIG=$(KILN_FLSUN_MCU_ADXL_OUT)/config OUT=$(KILN_FLSUN_MCU_ADXL_OUT)/ \
		CROSS_PREFIX=$(KILN_FLSUN_MCU_ARM)
	# USB on PA11/PA12, 8 MHz, at 0x08007000, with the ADXL345: else the
	# board never answers, or can't measure
	grep -qx 'CONFIG_MACH_STM32F103=y' $(KILN_FLSUN_MCU_ADXL_OUT)/config
	grep -qx 'CONFIG_FLASH_APPLICATION_ADDRESS=0x8007000' $(KILN_FLSUN_MCU_ADXL_OUT)/config
	grep -qx 'CONFIG_STM32_USB_PA11_PA12=y' $(KILN_FLSUN_MCU_ADXL_OUT)/config
	grep -qx 'CONFIG_STM32_CLOCK_REF_8M=y' $(KILN_FLSUN_MCU_ADXL_OUT)/config
	grep -qx 'CONFIG_WANT_ADXL345=y' $(KILN_FLSUN_MCU_ADXL_OUT)/config
	cp $(KILN_FLSUN_MCU_ADXL_OUT)/klipper.bin $(KILN_FLSUN_MCU_ADXL_OUT)/klipper.dict \
		$(@D)/mcu/adxl/
	cp $(KILN_FLSUN_MCU_ADXL_OUT)/config $(@D)/mcu/adxl/klipper.config
	cd $(@D)/mcu/adxl && \
		$(KILN_FLSUN_MCU_ARM)as -o ramflash.o ramflash.S && \
		$(KILN_FLSUN_MCU_ARM)ld -Ttext=0x20005200 -e ramflash -o ramflash.elf ramflash.o && \
		$(KILN_FLSUN_MCU_ARM)objcopy -O binary ramflash.elf ramflash.bin && \
		test "$$($(KILN_FLSUN_MCU_ARM)nm ramflash.elf | awk '$$3=="ops"{print $$1}')" = 200052d0 && \
		$(KILN_FLSUN_MCU_ARM)as -o shim.o shim.S && \
		$(KILN_FLSUN_MCU_ARM)ld -Ttext=0x08001538 -e reset -o shim.elf shim.o && \
		$(KILN_FLSUN_MCU_ARM)objcopy -O binary shim.elf shim.bin && \
		test "$$(wc -c < shim.bin)" -eq 16 && \
		rm -f ramflash.o ramflash.elf shim.o shim.elf && \
		sha256sum klipper.bin klipper.dict ramflash.bin shim.bin > SHA256SUMS
endef

define KILN_FLSUN_MCU_BUILD_CMDS
	$(KILN_FLSUN_MCU_BUILD_FIRMWARE)
	$(KILN_FLSUN_MCU_BUILD_ADXL)
	rm -rf $(@D)/klipper-scripts
	mkdir -p $(@D)/klipper-scripts/scripts $(@D)/klipper-scripts/lib
	cp -a $(KLIPPER_DIR)/scripts/spi_flash $(KLIPPER_DIR)/scripts/update_mks_robin.py \
		$(@D)/klipper-scripts/scripts/
	cp -a $(KLIPPER_DIR)/lib/fatfs $(@D)/klipper-scripts/lib/
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -O2 -shared -fPIC -flto -fwhole-program \
		-fno-use-linker-plugin -o $(@D)/klipper-scripts/scripts/spi_flash/fatfs.so \
		$(KLIPPER_DIR)/lib/fatfs/ff.c $(KLIPPER_DIR)/lib/fatfs/ffsystem.c \
		$(KLIPPER_DIR)/lib/fatfs/ffunicode.c \
		$(KLIPPER_DIR)/scripts/spi_flash/fatfs_api.c
endef

define KILN_FLSUN_MCU_INSTALL_TARGET_CMDS
	# Klipper's spi_flash with its fatfs.so, the Robin Nano image converter
	# and FatFs (install-emmc copies them to the eMMC system, whose gcc
	# rebuilds the .so there). fatfs.so last, so it is newer than its
	# sources and spi_flash never runs gcc
	rm -rf $(TARGET_DIR)/usr/lib/klipper/scripts $(TARGET_DIR)/usr/lib/klipper/lib
	cp -a $(@D)/klipper-scripts/scripts $(@D)/klipper-scripts/lib \
		$(TARGET_DIR)/usr/lib/klipper/
	touch $(TARGET_DIR)/usr/lib/klipper/scripts/spi_flash/fatfs.so
	rm -rf $(TARGET_DIR)/usr/lib/kiln-flsun-mcu $(TARGET_DIR)/usr/lib/kiln-t1-mcu
	mkdir -p $(TARGET_DIR)/usr/lib/kiln-flsun-mcu
	cp -a $(@D)/kiln_t1_mcu.py $(@D)/kiln_flsun_adxl.py $(@D)/mcu $(@D)/tools \
		$(TARGET_DIR)/usr/lib/kiln-flsun-mcu/
	chmod 0755 $(TARGET_DIR)/usr/lib/kiln-flsun-mcu/kiln_t1_mcu.py \
		$(TARGET_DIR)/usr/lib/kiln-flsun-mcu/kiln_flsun_adxl.py \
		$(TARGET_DIR)/usr/lib/kiln-flsun-mcu/tools/*.py
	ln -sf ../lib/kiln-flsun-mcu/kiln_flsun_adxl.py \
		$(TARGET_DIR)/usr/bin/kiln-flsun-adxl
	ln -sfn kiln-flsun-mcu $(TARGET_DIR)/usr/lib/kiln-t1-mcu
	ln -sf ../lib/kiln-flsun-mcu/kiln_t1_mcu.py \
		$(TARGET_DIR)/usr/bin/kiln-flsun-mcu
	ln -sf kiln-flsun-mcu $(TARGET_DIR)/usr/bin/kiln-t1-mcu
	rm -f $(TARGET_DIR)/etc/init.d/S60kiln-t1-mcu
	$(INSTALL) -D -m 0755 $(@D)/S60kiln-flsun-mcu \
		$(TARGET_DIR)/etc/init.d/S60kiln-flsun-mcu
	$(INSTALL) -D -m 0644 $(@D)/t1-mcu.conf \
		$(TARGET_DIR)/usr/share/kiln/t1-mcu.conf
	# [kiln_flsun_mcu]: the on-screen prompt (after klipper's install,
	# which replaces klippy/); [kiln_t1_mcu], its earlier name, loads it too
	$(INSTALL) -D -m 0644 $(@D)/klippy/kiln_flsun_mcu.py \
		$(TARGET_DIR)/usr/lib/klipper/klippy/extras/kiln_flsun_mcu.py
	$(INSTALL) -D -m 0644 $(@D)/klippy/kiln_t1_mcu.py \
		$(TARGET_DIR)/usr/lib/klipper/klippy/extras/kiln_t1_mcu.py
endef

$(eval $(generic-package))
