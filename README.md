# HomeWizard Cloud – Temperature Humidity Meter

Unofficial Home Assistant integration that reads the **HomeWizard Temperature Humidity Meter**
through the HomeWizard cloud, until HomeWizard releases a local API for this meter.

## What you get

Per meter, one device with:

- Temperature (°C)
- Humidity (%)
- Battery level (text, as the cloud reports it, e.g. `medium`) – diagnostic
- Last update (time the cloud last sent data for this meter) – diagnostic

The meter measures every 5 minutes but sends its data about once an hour
(or straight away when the temperature changes by 1 °C), so values are not live.

## Installation (HACS)

1. HACS → ⋮ → Custom repositories → add this repository, category **Integration**.
2. Download **HomeWizard Cloud Temperature Humidity Meter** and restart Home Assistant.
3. Settings → Devices & services → Add integration → **HomeWizard Cloud Temperature Humidity Meter**.
4. Sign in with your HomeWizard app account.

Meters added later in the HomeWizard app appear after reloading the integration.

## Notes

- This uses the **unofficial** HomeWizard cloud API. It can stop working when HomeWizard changes
  its cloud. Don't build anything critical on it.
- When HomeWizard adds a local API for this meter, switch to the official HomeWizard integration
  and remove this one.
- Settings → Devices & services → this integration → ⋮ → *Download diagnostics* shows the raw
  data the cloud sends (credentials removed), useful if field names change.

## Credits

Cloud protocol research by Sven Serlier; the field names for this meter come from the
`thermohygrometer` driver in [jtebbens/com.homewizard](https://github.com/jtebbens/com.homewizard),
and the client approach from [MauroDruwel/homewizard-cloud](https://github.com/MauroDruwel/homewizard-cloud).
