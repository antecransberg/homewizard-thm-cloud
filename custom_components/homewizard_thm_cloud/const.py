"""Constants for the HomeWizard Cloud Temperature Humidity Meter integration."""

from __future__ import annotations

DOMAIN = "homewizard_thm_cloud"
MANUFACTURER = "HomeWizard"
MODEL = "Temperature Humidity Meter"

# Device type the HomeWizard cloud uses for the Temperature Humidity Meter.
DEVICE_TYPE = "thermohygrometer"

AUTH_URL = "https://api.homewizardeasyonline.com/v1/auth/account/token?include=account"
LOCATIONS_URL = "https://homes.api.homewizard.com/locations"
MAIN_WS_URL = "wss://energy-app-ws.homewizard.com/ws/"

# The cloud websocket checks the client identity in the "hello" message.
# These are the identities used by the community HomeWizard clients
# (MauroDruwel/homewizard-cloud and jtebbens/com.homewizard). The first one
# that the cloud accepts is used.
HELLO_IDENTITIES: tuple[dict[str, object], ...] = (
    {
        "compatibility": 5,
        "os": "android",
        "source": "nl.homewizard.android.energy",
        "version": (
            "nl.homewizard.android.energy/1.25.9(124) Dalvik/2.1.0 "
            "(Linux; U; Android 12; sdk_gphone64_x86_64 Build/SE1A.220826.008)"
        ),
    },
    {
        "compatibility": 5,
        "os": "homey",
        "source": "com.homewizard",
        "version": "com.homewizard/3.0.0",
    },
)

# State keys sent by the meter (see jtebbens/com.homewizard thermohygrometer driver).
KEY_TEMPERATURE = "active_temperature_ext_c"
KEY_HUMIDITY = "active_humidity_pct"
KEY_BATTERY = "battery"

REQUEST_TIMEOUT = 30
# The meter sends its data about once an hour, so a quiet socket is normal.
# After this many seconds without any message we resubscribe / reconnect.
WS_IDLE_TIMEOUT = 2 * 60 * 60
RECONNECT_DELAY_MIN = 5
RECONNECT_DELAY_MAX = 300
# Values older than this are shown as unavailable.
STALE_AFTER = 24 * 60 * 60
