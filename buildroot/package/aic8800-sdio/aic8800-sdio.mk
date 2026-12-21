################################################################################
#
# aic8800-sdio
#
################################################################################

# AIC8800D80 SDIO Wi-Fi for FLSUN T1 boards without the AP6212
# (docs/flsun/wifi.md).
#
# radxa-pkg/aic8800 78d6075 = AIC's aic8800d_linux_sdk_V4.0_2024_1119_06da8476,
# the SDK release FLSun built its stock 4.19 modules from. Its aic8800D80
# firmware is byte-identical to the stock firmware (all 13 files). Keep the
# driver and the firmware from the same commit.
#
# Built against Buildroot's kernel (the board's Rockchip 6.1). The modules
# go to /usr/lib/kiln/aic8800, not /lib/modules, so nothing autoloads them
# on AP6212 boards: S36wifi (flsunt1-system) insmods them when the SDIO
# chip is AIC's.
AIC8800_SDIO_VERSION = 78d6075fd52e0fc5f774cdeb208b150ebb3a2c9e
AIC8800_SDIO_SITE = $(call github,radxa-pkg,aic8800,$(AIC8800_SDIO_VERSION))
AIC8800_SDIO_LICENSE = GPL (driver, MODULE_LICENSE), GPL-3.0 (radxa packaging), AIC firmware (binary, as shipped in radxa's aic8800-firmware package)
AIC8800_SDIO_LICENSE_FILES = LICENSE

AIC8800_SDIO_DEPENDENCIES = linux
AIC8800_SDIO_DRV = $(@D)/src/SDIO/driver_fw/driver/aic8800
AIC8800_SDIO_FW = $(@D)/src/SDIO/driver_fw/fw/aic8800D80

define AIC8800_SDIO_BUILD_CMDS
	$(LINUX_MAKE_ENV) $(MAKE) $(LINUX_MAKE_FLAGS) -C $(LINUX_DIR) \
		M=$(AIC8800_SDIO_DRV) CONFIG_AIC8800_BTLPM_SUPPORT= modules
endef

define AIC8800_SDIO_INSTALL_TARGET_CMDS
	mkdir -p $(TARGET_DIR)/usr/lib/kiln/aic8800
	for m in aic8800_bsp/aic8800_bsp.ko aic8800_fdrv/aic8800_fdrv.ko; do \
		$(TARGET_STRIP) --strip-debug -o $(TARGET_DIR)/usr/lib/kiln/aic8800/$${m#*/} \
			$(AIC8800_SDIO_DRV)/$$m || exit 1; \
	done
	echo $(LINUX_VERSION_PROBED) > $(TARGET_DIR)/usr/lib/kiln/aic8800/kernel.release
	echo "radxa-pkg/aic8800 $(AIC8800_SDIO_VERSION) (aic8800d_linux_sdk_V4.0_2024_1119_06da8476)" \
		> $(TARGET_DIR)/usr/lib/kiln/aic8800/VERSION
	rm -rf $(TARGET_DIR)/lib/firmware/aic8800D80
	mkdir -p $(TARGET_DIR)/lib/firmware/aic8800D80
	cp $(AIC8800_SDIO_FW)/* $(TARGET_DIR)/lib/firmware/aic8800D80/
endef

$(eval $(generic-package))
