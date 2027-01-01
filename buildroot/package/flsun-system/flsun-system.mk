################################################################################
#
# flsun-system
#
################################################################################

# The boot layer every FLSun printer on a microSD card shares (Config.in):
# files in rootfs/, installed as they are. The board's own half
# (flsunt1-system, flsunv400-system) provides /usr/lib/kiln/flsun-board.sh,
# which these scripts source.
FLSUN_SYSTEM_VERSION = 1
FLSUN_SYSTEM_SITE = $(BR2_EXTERNAL_AD5X_PATH)/package/flsun-system/rootfs
FLSUN_SYSTEM_SITE_METHOD = local
FLSUN_SYSTEM_LICENSE = GPL-3.0-or-later

define FLSUN_SYSTEM_INSTALL_TARGET_CMDS
	# Only rootfs/'s own entries: $(@D) also holds Buildroot's .stamp_*
	# and .files-list* files
	for f in $(@D)/*; do cp -a "$$f" $(TARGET_DIR)/ || exit 1; done
	chmod 0755 $(TARGET_DIR)/usr/bin/kiln-flsun-update \
		$(TARGET_DIR)/usr/lib/kiln/device/os-update \
		$(TARGET_DIR)/usr/lib/kiln/device/mcu-flash \
		$(TARGET_DIR)/usr/lib/kiln/device/adxl-flash \
		$(TARGET_DIR)/usr/lib/kiln/card-gpt.py \
		$(TARGET_DIR)/etc/init.d/S03kiln-mnt \
		$(TARGET_DIR)/etc/init.d/S04kiln-data \
		$(TARGET_DIR)/etc/init.d/S99kiln-slot
	$(FLSUN_SYSTEM_INSTALL_HEALTH_CONF)
endef

# When a start counts as working (docs/boot-slots.md "Boot confirmation"):
# CONFIRM from the printer's board/<printer>/device.toml ([boot]
# confirm), then this package's settings (health.conf) into
# /etc/kiln/health.conf, read by kiln-system's
# /usr/libexec/kiln/printer-health and S99kiln-slot. With "printer-stack"
# printer-health confirms a slot's trial start; with "ssh" S99kiln-slot
# confirms it as soon as start-up gets there.
FLSUN_SYSTEM_DEPENDENCIES += host-python3
FLSUN_SYSTEM_PKGDIR = $(BR2_EXTERNAL_AD5X_PATH)/package/flsun-system
FLSUN_SYSTEM_PRINTER = $(call qstrip,$(BR2_KILN_PRINTER))
define FLSUN_SYSTEM_INSTALL_HEALTH_CONF
	c=$$($(HOST_DIR)/bin/python3 $(BR2_EXTERNAL_AD5X_PATH)/board/common/kiln_device.py \
		get $(BR2_EXTERNAL_AD5X_PATH)/board/$(FLSUN_SYSTEM_PRINTER)/device.toml confirm) && \
	mkdir -p $(TARGET_DIR)/etc/kiln && \
	{ printf "# $(FLSUN_SYSTEM_PRINTER)'s (board/$(FLSUN_SYSTEM_PRINTER)/device.toml [boot] confirm)\nCONFIRM=%s\n" "$$c" && \
	  cat $(FLSUN_SYSTEM_PKGDIR)/health.conf; } > $(TARGET_DIR)/etc/kiln/health.conf
endef

$(eval $(generic-package))
