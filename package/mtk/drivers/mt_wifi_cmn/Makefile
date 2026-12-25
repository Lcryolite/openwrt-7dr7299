# All rights reserved.
#
# This is free software, licensed under the GNU General Public License v2.
# See /LICENSE for more information.

include $(TOPDIR)/rules.mk

# Upstream archive from chasey-dev/objs, release v1 on GitHub.
# mt7993_20250613-415824.tar.xz, SHA-256 e2900a672a5151aed85f6711240db1ddcf5eed317fd620485a0ee6aee060cfb4
# The MAC interface header lives in mt_wifi7/src/mt_wifi/include/os/mt_linux.h.
PKG_NAME:=mt_wifi_cmn
PKG_VERSION:=2025.06.13~415824
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

# 415824 ships the common interface in OSAL and has no standalone mt_linux.c.
define Package/kmod-mt_wifi_cmn
  SECTION:=kernel
  CATEGORY:=Kernel modules
  SUBMENU:=Drivers
  TITLE:=MediaTek WiFi common layer (OSAL compatibility package)
  DEPENDS:=+kmod-mt_wifi_osal
endef

define Build/Compile
endef

define Package/kmod-mt_wifi_cmn/install
endef

$(eval $(call BuildPackage,kmod-mt_wifi_cmn))
