"""Constants for Tenda Local."""

DOMAIN = "tenda_local"
AES_IV = b"EU5H62G9ICGRNI43"
SCAN_SECONDS = 60
MAX_BACKOFF_SECONDS = 900
MIN_LOGIN_ATTEMPTS_LEFT = 2
MAX_RESERVATIONS = 32
CONF_ALLOW_CHANGES = "allow_changes"
MODULES = ["meshTopo", "deviceList", "wanStatus", "staticIPList", "lanCfg"]
