# Vehicle Profiles - DO NOT DOWNLOAD THESE DIRECTLY

This folder contains various vehicle profiles to enable people to easily get their car working with WiCAN adapters. To use them please download the main [vehicle profiles](../vehicle_profiles.json) file

The Names of files/folders do not matter to the end result, they are just there to help organize the various files.

If you would like to add/update a car please make sure it is formatted properly, see various car configs for examples

**car_model**: "Make: Model"

**init**: Initialization string. AT command to initialize the OBD adapter, such as setting the protocol, header, and any other car-specific commands relevant to OBD communication. Every command must end with a semicolon ;

**pids**: Parameter ID request

**parameters**: Parameters within a specific PID request. A PID response might contain multiple parameters, such as battery State of Health (SoH) and battery voltage. This object is structured as a set of short name - expression pairs

**short_name**: No whitespace and not necessarily human readable

**expression**: The expression used to calculate the parameter value

**filters** (optional, WiCAN PRO only): passive CAN filters, broadcast frames that are decoded without sending a request. Each entry has a **frame_id** (hex string such as "0x284"), an optional **monitor_ms** (how long to wait for the frame, default 1000) and **period_ms**, and **parameters** in the same short name: expression form as a PID. Expressions index the frame data, B0 is the first data byte:

```
    "filters": [
        {
          "frame_id": "0x284",
          "monitor_ms": 500,
          "parameters": {
                  "SPEED": "[B4:B5]/98"
          }
        }
    ]
```

A frame on another bus than the car's OBD pins names it with **bus** (firmware 6.0.0-beta.16 or later): `ms` (MS CAN, pins 3 and 11), `sw` (single-wire CAN, pin 1) or `ch` (CH CAN, pins 12 and 13), and **bus_kbps** when that bus runs at another speed than usual.

**The car's own GPS** (WiCAN PRO, firmware with the `car_gps` component; on older firmware these are plain parameters): a profile whose parameters include `GPS_LAT` and `GPS_LON` (degrees) gives WiCAN the car's position. It is served behind `/api/gps` and Home Assistant's device tracker, as a USB receiver's fix is, when no receiver has one. `GPS_ALT` (m), `GPS_SPEED` (km/h), `GPS_HEADING` (degrees) and `GPS_HDOP` are optional. They may come from a filter (a frame a telematics module broadcasts) or from a PID, and the expressions do the decoding, so no car needs firmware of its own. Latitude and longitude must come from one frame, or from two PIDs asked one after the other. A reading the car marks invalid can be dropped by pushing it outside the range in params.json: the GM profile adds `B0:6*1000` for OnStar's invalid flag. GM cars with OnStar (GMLAN), on single-wire CAN, from the Volt profile:

```
        {
          "frame_id": "0x102AA097",
          "bus": "sw",
          "monitor_ms": 1500,
          "period_ms": 10000,
          "parameters": {
                  "GPS_LAT": "(([S0:S3] & 1073741823) - B0:5*1073741824)/3600000 + B0:6*1000",
                  "GPS_LON": "(([S4:S7] & 2147483647) - B4:6*2147483648)/3600000 + B4:7*1000"
          }
        }
```

Every parameter must have a corresponding entry in [params.json](../.vehicle_profiles/params.json) with the following information:

**short_name**: Identical to the entry in the vehicle profile

**description**: A longer, human-readable descriptive name

**settings**: An object structred as a set with two fields: unit and class

**unit**: The unit of the parameter, e.g., %, °C, or others, see [Home Assistant List](https://www.home-assistant.io/integrations/sensor/#device-class)

**class**: The class of the sensor, see [Home Assistant List](https://www.home-assistant.io/integrations/sensor/#device-class)

**min**: The minimum value of the sensor

**max**: The maximum value of the sensor

**type**: The type of the sensor

**Example:**

```
{
    "car_model": "Hyundai: Ioniq5/Ioniq6/Kona",
    "init": "ATSH7E4;ATST96;",
    "pids": [
        {
          "pid": "2201019",
          "parameters": {
                  "SOC_BMS": "B10/2",
                  "Aux_Batt_Volts": "B38*0.1"
          }
        },
        {
          "pid": "2201057",
          "parameters": {
                  "SOH": "[B34:B35]/10"
          }

        }
    ]
}

```

**Example coresponding entry in params.json:**

```
  "SOC_BMS": {
    "description": "State of charge according to the BMS.",
    "settings": {
      "unit": "%",
      "class": "battery",
      "min": "0",
      "max": "100"
    }
  }
```
