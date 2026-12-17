### Update instructions
- Firmware 6.x: open the device page, System > Firmware update > Check for updates, or upload `wican-fw_obd_pro_v{version}.bin` by hand.
- Firmware 4.x: open the configuration page, System tab, Firmware Update section, upload `wican-fw_obd_pro_v{version}.bin` and press Update. The first boot restarts once more; see Before you update.
- Home Assistant: the integration's Firmware update entity offers stable versions only.

### In case of a boot loop
Perform a [factory reset](https://meatpihq.github.io/wican-fw/factory-reset/factory-reset).

### Home Assistant
Firmware 6.x needs the [meatpi-multi-device](https://github.com/meatpiHQ/ha-wican/tree/meatpi-multi-device) line of the ha-wican integration, and from 6.0.0-beta.19 on its newest version: update it, restart Home Assistant and give it WiCAN's admin password when it asks.
