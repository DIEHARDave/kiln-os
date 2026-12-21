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
# deltakit-klipper (DIEHARDave/deltakit-klipper, GPL-3.0), unchanged;
# mcu/firmware is its v0.13.0-816 build for the T1 Pro (app at 0x08007000,
# USART3 250000).
KILN_FLSUN_MCU_SITE = $(BR2_EXTERNAL_AD5X_PATH)/package/kiln-flsun-mcu/src
KILN_FLSUN_MCU_SITE_METHOD = local
KILN_FLSUN_MCU_LICENSE = GPL-3.0-or-later
KILN_FLSUN_MCU_DEPENDENCIES = klipper python3

# Klipper's spi_flash (the T1 Pro's mainboard flashes from its own microSD)
# loads fatfs.so, which it would build with gcc on first use; the printer
# has none, so it is built here from Klipper's sources (klipper.mk doesn't
# install scripts/ or lib/: only the T1 uses them)
define KILN_FLSUN_MCU_BUILD_CMDS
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
	cp -a $(@D)/kiln_t1_mcu.py $(@D)/mcu $(@D)/tools \
		$(TARGET_DIR)/usr/lib/kiln-flsun-mcu/
	chmod 0755 $(TARGET_DIR)/usr/lib/kiln-flsun-mcu/kiln_t1_mcu.py \
		$(TARGET_DIR)/usr/lib/kiln-flsun-mcu/tools/*.py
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
