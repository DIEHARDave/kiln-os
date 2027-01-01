################################################################################
#
# flsunt1-system
#
################################################################################

# The FLSUN T1's own half of the FLSun boot layer (Config.in): files in
# rootfs/, installed as they are; the shared half is flsun-system.
FLSUNT1_SYSTEM_VERSION = 1
FLSUNT1_SYSTEM_SITE = $(BR2_EXTERNAL_AD5X_PATH)/package/flsunt1-system/rootfs
FLSUNT1_SYSTEM_SITE_METHOD = local
FLSUNT1_SYSTEM_LICENSE = GPL-3.0-or-later
FLSUNT1_SYSTEM_DEPENDENCIES = flsun-system

define FLSUNT1_SYSTEM_INSTALL_TARGET_CMDS
	# Only rootfs/'s own entries: $(@D) also holds Buildroot's .stamp_*
	# and .files-list* files
	for f in $(@D)/*; do cp -a "$$f" $(TARGET_DIR)/ || exit 1; done
	chmod 0755 $(TARGET_DIR)/usr/bin/kiln-wifi-report \
		$(TARGET_DIR)/usr/bin/kiln-emmc-install \
		$(TARGET_DIR)/usr/bin/kiln-flsun-factory \
		$(TARGET_DIR)/usr/lib/kiln/flsun-factory-write \
		$(TARGET_DIR)/usr/lib/kiln/emmc-gpt.py
	for s in S00kiln-boot-wdt S00kiln-card S01kilnlog S05splash S36wifi S39kiln-wifi; do \
		chmod 0755 $(TARGET_DIR)/etc/init.d/$$s || exit 1; \
	done
	# The shared FLSun scripts (flsun-system) read the T1's slot state and
	# partitions through flsun-board.sh; kiln-t1-update is the update
	# tool's earlier name (os-update and older docs use it)
	ln -sf t1-slot.sh $(TARGET_DIR)/usr/lib/kiln/flsun-board.sh
	ln -sf kiln-flsun-update $(TARGET_DIR)/usr/bin/kiln-t1-update
endef

$(eval $(generic-package))
