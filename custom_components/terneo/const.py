"""Constants for the terneo integration."""

from datetime import timedelta

DOMAIN = "terneo"
MANUFACTURER = "terneo"

CONF_SERIAL = "serial"
CONF_HARDWARE = "hardware"

DEFAULT_NAME = "Terneo"
DEFAULT_SCAN_INTERVAL = timedelta(seconds=30)
# The schedule rarely changes; don't poll it every cycle.
SCHEDULE_REFRESH = timedelta(minutes=10)

ISSUE_LAN_BLOCK = "lan_block_{}"
ISSUE_YAML = "deprecated_yaml"
