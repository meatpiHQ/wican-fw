# The Motion card probe: live data, level and direction

Command: `cd tools/webui_preview && MEATPI_COMPONENTS_PATH=<live components tree> python make_preview.py && node probe_imu.mjs [--shots <dir>]`

Needs: PC, node + playwright with Chrome (the layout is part of what is checked).

The index row and the other stages: [../TESTING.md](../TESTING.md). The unit's side: [imulive.md](imulive.md).

## What it covers

The page Advanced, card "Motion (IMU)", over the mock (2026-12-16):

- live data is off as shipped, and then neither the rows "Live values" and
  "Level and direction" nor the three choices (samples a second, the two
  ranges) show;
- switched on but not restarted: the button is off, and both rows say why;
- the live values: acceleration and rotation, three axes in columns, as the
  device says them, about once a second and never two requests at a time;
  "-" for a sensor that does not answer; a request without an answer changes
  nothing; the widest values there are fit a phone; the bubble names the
  axes;
- the row "Level and direction" looks like the page's other rows: plain text at the left, a small
  button at the right edge, no status pill (Ali, 2026-12-16), on a desktop
  and on a phone, and nothing makes the page wider;
- the dialog in three steps (find level, find forward, check) follows what
  the device says: the bar moves, a car that moves is named, Cancel cancels,
  a failed one can be tried again, "Start over" changes nothing until "Find
  level", a closed dialog stops asking; signs are words ("braking", "to the
  left");
- looking at it stages no setting.

## Records

- 2026-12-16: `IMU PROBE PASS` (39 checks); the neighbours the same day:
  smoke (24 routes, 0 errors), power_flag, adv, automate, destinations,
  std_choice, backup and monitor pass.

## Traps

- The mock plays the device: a set-up that takes minutes of driving runs in
  seconds there. The real one was never driven ([imulive.md](imulive.md)).
