include $(TOPDIR)/rules.mk

PKG_NAME:=7dr7299-data
PKG_RELEASE:=2
include $(INCLUDE_DIR)/package.mk

define Package/7dr7299-data
  SECTION:=base
  CATEGORY:=Base system
  TITLE:=TL-7DR7299 v1 data disk and first boot settings
  DEPENDS:=@TARGET_mediatek_filogic_a73_DEVICE_tplink_tl-7dr7299-v1 +block-mount +kmod-fs-ext4 +kmod-usb-storage +dropbear +default-settings-chn
endef

define Build/Compile
endef

define Package/7dr7299-data/install
	$(INSTALL_DIR) $(1)/etc/uci-defaults $(1)/etc/hotplug.d/block $(1)/etc/init.d
	$(INSTALL_BIN) ./files/geo-usb $(1)/etc/geo-usb
	$(INSTALL_BIN) ./files/geo-usb.init $(1)/etc/init.d/geo-usb
	$(INSTALL_BIN) ./files/99-router-data $(1)/etc/uci-defaults/99-router-data
	$(INSTALL_DATA) ./files/95-geo-usb $(1)/etc/hotplug.d/block/95-geo-usb
endef

$(eval $(call BuildPackage,7dr7299-data))
