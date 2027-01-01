# SPDX-License-Identifier: GPL-3.0-or-later
# Sourced by the FLSUN V400's uboot/build.sh and linux/build.sh: Arm's GNU
# toolchain 14.2.Rel1, bare-metal AArch64, for the SPL, BL31, U-Boot and
# the kernel (all AArch64 code; Buildroot's own toolchain builds the
# 32-bit userland). sha256 as Arm publishes it (.sha256asc next to the
# file). Both stages use one copy, in V400_UBOOT_WORK, which the caller
# sets before sourcing this.
TC_NAME=arm-gnu-toolchain-14.2.rel1-x86_64-aarch64-none-elf
TC_URL=${TC_URL:-https://developer.arm.com/-/media/Files/downloads/gnu/14.2.rel1/binrel/$TC_NAME.tar.xz}
TC_SHA256=eb54c4727440d03199a6af9a6d021e77f45410cad39effce4e5a1c10a88b7f04
TC_HOME=${V400_UBOOT_WORK:?set V400_UBOOT_WORK before sourcing toolchain.sh}
TC_DIR=$TC_HOME/$TC_NAME
CROSS=$TC_DIR/bin/aarch64-none-elf-

tc_fetch() {	# download and unpack the toolchain once
	[ ! -x "${CROSS}gcc" ] || return 0
	printf '\n=== %s\n' "toolchain $TC_NAME"
	mkdir -p "$TC_HOME"
	curl -fL -o "$TC_HOME/$TC_NAME.tar.xz.part" "$TC_URL"
	echo "$TC_SHA256  $TC_HOME/$TC_NAME.tar.xz.part" | sha256sum -c -
	tar -xJf "$TC_HOME/$TC_NAME.tar.xz.part" -C "$TC_HOME"
	rm -f "$TC_HOME/$TC_NAME.tar.xz.part"
}
