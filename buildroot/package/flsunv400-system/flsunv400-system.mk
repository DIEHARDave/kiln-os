################################################################################
#
# flsunv400-system
#
################################################################################

# The FLSUN V400's own half of the FLSun boot layer (Config.in): files in
# rootfs/, installed as they are; the shared half is flsun-system.
FLSUNV400_SYSTEM_VERSION = 1
FLSUNV400_SYSTEM_SITE = $(BR2_EXTERNAL_AD5X_PATH)/package/flsunv400-system/rootfs
FLSUNV400_SYSTEM_SITE_METHOD = local
FLSUNV400_SYSTEM_LICENSE = GPL-3.0-or-later
FLSUNV400_SYSTEM_DEPENDENCIES = flsun-system

define FLSUNV400_SYSTEM_INSTALL_TARGET_CMDS
	# Only rootfs/'s own entries: $(@D) also holds Buildroot's .stamp_*
	# and .files-list* files
	for f in $(@D)/*; do cp -a "$$f" $(TARGET_DIR)/ || exit 1; done
	for p in usr/bin/kiln-v400-bootscript usr/bin/kiln-v400-beep \
			usr/bin/kiln-sound usr/libexec/kiln-sound-pcm \
			usr/libexec/kiln-net-hotplug \
			usr/libexec/kiln-net-watchdog usr/libexec/kiln-usb-recovered; do \
		chmod 0755 $(TARGET_DIR)/$$p || exit 1; \
	done
	for s in S00kiln-boot-wdt S00kiln-card S01kilnlog \
			S05kiln-display S34kiln-codec S39kiln-bt-addr S41kiln-usb-net \
			S42kiln-net-watchdog; do \
		chmod 0755 $(TARGET_DIR)/etc/init.d/$$s || exit 1; \
	done
	# The shared FLSun scripts (flsun-system) read the V400's slot state
	# and partitions through flsun-board.sh; kiln-v400-update is the update
	# tool's earlier name (os-update and older docs use it)
	ln -sf v400-slot.sh $(TARGET_DIR)/usr/lib/kiln/flsun-board.sh
	ln -sf kiln-flsun-update $(TARGET_DIR)/usr/bin/kiln-v400-update
endef

# BlueZ builds btmgmt (S39kiln-bt-addr gives the Bluetooth chip its
# address with it) but leaves it out of the install
ifeq ($(BR2_PACKAGE_BLUEZ5_UTILS_TOOLS),y)
define FLSUNV400_SYSTEM_INSTALL_BTMGMT
	$(INSTALL) -D -m 0755 $(BLUEZ5_UTILS_DIR)/tools/btmgmt \
		$(TARGET_DIR)/usr/bin/btmgmt
endef
BLUEZ5_UTILS_POST_INSTALL_TARGET_HOOKS += FLSUNV400_SYSTEM_INSTALL_BTMGMT
endif

$(eval $(generic-package))
