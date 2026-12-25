# SPDX-License-Identifier: GPL-2.0-only

include $(TOPDIR)/rules.mk
include $(INCLUDE_DIR)/kernel.mk

# Upstream: https://github.com/RuijieNetworksCommunity/rtl8261-phy-driver.git
# Archive SHA-256: a8dcba9ca42920f54bbf1f7e532d6547d6ddd64e2005fa80a20772d38f33cdcc
PKG_NAME:=rtl8261d
PKG_VERSION:=2026.04.21~$(call version_abbrev,19fa6fa8347026f35b6cb41a5785b76e0e315b14)
PKG_RELEASE:=1

PKG_LICENSE:=GPL-2.0-only
# The upstream archive lacks a license file. Use the text from OpenWrt LICENSES/GPL-2.0.
PKG_LICENSE_FILES:=LICENSE
PKG_MAINTAINER:=StarField Xu <air_jinkela@163.com>

PKG_BUILD_PARALLEL:=1

include $(INCLUDE_DIR)/package.mk

define KernelPackage/phy-rtl8261d
  SUBMENU:=Network Devices
  TITLE:=Realtek RTL8261D 10 Gigabit PHY driver
  FILES:=$(PKG_BUILD_DIR)/rtl8261d.ko
  AUTOLOAD:=$(call AutoLoad,18,rtl8261d,1)
endef

define Build/Compile
	+$(KERNEL_MAKE) $(PKG_JOBS) \
		M="$(PKG_BUILD_DIR)" \
		CONFIG_REALTEK_PHY_RTL8261D=m \
		modules
endef

$(eval $(call KernelPackage,phy-rtl8261d))
