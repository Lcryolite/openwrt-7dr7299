include $(TOPDIR)/rules.mk

PKG_NAME:=maofan
PKG_VERSION:=1.3.2
PKG_RELEASE:=1
PKG_LICENSE:=Apache-2.0

include $(INCLUDE_DIR)/package.mk

RELEASE_URL:=https://github.com/huladabang/luci-theme-maofan/releases/download/v$(PKG_VERSION)
IPK_SUFFIX:=_$(PKG_VERSION)-r1_all.ipk
STUN_FILE:=maofan-stun-$(PKG_VERSION)-linux-arm64

define Download/luci-app-maofan
  URL:=$(RELEASE_URL)
  FILE:=luci-app-maofan$(IPK_SUFFIX)
  HASH:=6e0ae0f0b7c0dc469a370ff0b5f2ab75059a84461fa908d548eac691d0fc492d
endef

define Download/luci-theme-maofan
  URL:=$(RELEASE_URL)
  FILE:=luci-theme-maofan$(IPK_SUFFIX)
  HASH:=7eb6d451a76df40a009dfce4b7171a1206ef9db38b18eaa4e1869d37fd22c27c
endef

define Download/maofan-data
  URL:=$(RELEASE_URL)
  FILE:=maofan-data$(IPK_SUFFIX)
  HASH:=9cc604c76127b6469529c23cde8ddbb2923fcb0f8496d32068708605a9b1de4e
endef

define Download/stun
  URL:=$(RELEASE_URL)
  URL_FILE:=maofan-stun-linux-arm64
  FILE:=$(STUN_FILE)
  HASH:=e6497494610f0acac4e0a36a36ee91b84889eea4edff85dc61e28d0237bbca15
endef

define Package/maofan-default
  SECTION:=luci
  CATEGORY:=LuCI
  PKGARCH:=all
  DEPENDS:=+luci-base
endef

define Package/luci-theme-maofan
  $(call Package/maofan-default)
  TITLE:=MaoFan LuCI theme
endef

define Package/luci-app-maofan
  $(call Package/maofan-default)
  TITLE:=MaoFan network dashboard
  DEPENDS+=+maofan-data
endef

define Package/maofan-data
  SECTION:=luci
  CATEGORY:=LuCI
  TITLE:=MaoFan collector and STUN probe
  DEPENDS:=@aarch64 +ucode +ucode-mod-fs +ucode-mod-ubus +ucode-mod-uci +rpcd
endef

define Package/maofan-data/conffiles
/etc/config/maofan
endef

define Build/Prepare
	$(INSTALL_DIR) $(PKG_BUILD_DIR)
endef

define Build/Configure
endef

define Build/Compile
endef

# Extract only the payload. OpenWrt handles package registration and init scripts.
define InstallPayload
	tar -xOzf $(DL_DIR)/$(1)$(IPK_SUFFIX) ./data.tar.gz | tar -xzf - -C $(2)
endef

define Package/luci-theme-maofan/install
	$(call InstallPayload,luci-theme-maofan,$(1))
	$(INSTALL_BIN) ./99-maofan-theme $(1)/etc/uci-defaults/
endef

define Package/luci-app-maofan/install
	$(call InstallPayload,luci-app-maofan,$(1))
endef

define Package/maofan-data/install
	$(call InstallPayload,maofan-data,$(1))
	$(INSTALL_BIN) $(DL_DIR)/$(STUN_FILE) $(1)/usr/libexec/maofan-stun
endef

$(eval $(call Download,luci-app-maofan))
$(eval $(call Download,luci-theme-maofan))
$(eval $(call Download,maofan-data))
$(eval $(call Download,stun))
$(eval $(call BuildPackage,maofan-data))
$(eval $(call BuildPackage,luci-app-maofan))
$(eval $(call BuildPackage,luci-theme-maofan))
