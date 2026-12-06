# A JSON text that nests too deep (the parser's limit, the settings bound, the compare)

Command: `.\test.ps1 nesting` (= `python tools\testbench\system\settings_nesting_bench.py --dut localhost:18081 --pi rpi001 --pi-ip 10.42.1.1`; the stage opens the tunnel through rpi001). Without `--pi` the push legs H0 to H9 are left out.

Needs: rpi001 (the tunnel, and the stand-in for Home Assistant that the bench starts on it). Prints `NESTING PASS`, 38 checks, two planned restarts, about 75 seconds. The bench writes one settings document (`mdns_manager`, one extra key), registers a webhook and adds one member to the Automate config file, and puts all three back as found.

The index row and the other stages: [../TESTING.md](../TESTING.md). The feature: `settings_manager`'s README in the components repo ("A settings document nests 12 levels at most", "The compare is the manager's own"), its `HTTP_API.md` (the two 400 answers), `settings_manager_json_equal()` in its API, `ha_webhooks`' README (the diff of a push), and `CONFIG_CJSON_NESTING_LIMIT` in `sdkconfig.defaults`. The pure half has host tests (`.\test.ps1 host settings_manager`, the 8 cases of `test_json.c`).

## What it covers

Two bounds that were missing until 2026-12-03, and one compare that is replaced. All of it was found through the vulnerability check of the software list (`python tools\sbom.py`), which named CVE-2026-67216 of cJSON 1.7.19.

- **The parser read 1000 levels** (the library's default) and calls itself once per level. Measured on the unit: 64 bytes of stack per level on the web server's task, whose stack has 12 KB. A text of about 170 levels, 340 bytes of `[[[...]]]`, would have used that stack up, and that stack lies in external RAM, where an overflow is not caught: it writes into whatever lies below. The limit is 24 levels now (1.5 KB of stack), for every JSON text the firmware reads, on every route and from every source.
- **A settings document could nest as deep as the parser allowed.** A document may hold keys no schema describes, and the library's compare (`cJSON_Compare`) takes twice as long with every level under such a key. Measured on the unit: saving a document of 20 levels a second time took 4.8 s, with the settings lock held; and once such a document is stored and the unit has restarted, every read of that component's settings runs the same compare for the "restart to apply" flag (1.3 s per read with 18 levels stored, 0.08 s as found). 30 levels would take about an hour. A settings document may nest 12 levels now (the deepest real one has 4), and the settings manager compares with a walk of its own that visits every member once.

- **The push to Home Assistant used the same compare** on a second text a client writes. In its `changed` mode a push leaves out what is equal to the push before, and it compared every top-level member of the Automate config file (`/data/autopid/config.json`) that way. `PUT /api/autopid/config` checks the keys it knows and stores the text whole, so a member of any shape can sit in it. Measured on the unit: with a member of 18 levels each push cost the push task 643 ms of CPU where 42 ms is usual, twice that with every level more, and the parser reads 24. The push compares with the settings manager's walk now (`settings_manager_json_equal()`), and so does the one other caller (the modem dongle's settings sync, which compares single values). `cJSON_Compare` is no longer in the image, and `tools\sbom.py` fails a release whose image links it again (`excluded_cves.yaml`, `not_linked`).

A level: a scalar is level 0, an object or an array is one level more than the deepest thing it holds. `{"a":1}` has 1 level.

| Check | What is asserted |
|---|---|
| N0 | the unit as a bench needs it: the bench's key is not in the document, nothing waits for a restart, the task `httpd` reports its stack headroom |
| S1 | a document of 13 levels is refused: 400 with `settings nested deeper than 12 levels`; nothing of it is stored. **A firmware that takes it fails here, is put back as found, and the bench sends nothing deeper** (the checks below would cost such a firmware its stack) |
| P1 | a text of 24 levels is read by the parser (the answer is the settings manager's refusal, so the text got that far); a text of 25 levels is refused by the parser (`body is not JSON`) |
| P2 | an array of 100 levels, an array of 1000, an object of 1000, and an array of 15000 levels on `POST /api/settings/backup` (the largest body the firmware takes) are all answered 400; the stack headroom of `httpd` after them is no lower than after the 24 levels, and at least 2 KB; nothing is stored |
| S2 | a document of exactly 12 levels is taken (`changed:true`); the same document again answers `changed:false` in under a second (the compare); the unit holds it and says a restart is pending |
| S3 | after a restart the document is still there, nothing is pending and the component is not degraded (the compare of what is stored with what was applied at boot); the component's settings come in under 1 s and the list of all components in under 2 s |
| S4 | a backup that carries a 13-level document for the component is refused as a whole, with the reason under the component's name; the unit holds what it held |
| H0 | no webhook is registered as found (the bench would replace it) and the Automate config is readable; the stand-in receiver on the Pi answers (plain http; it keeps the names of each push's sections, never the values) |
| H1 | a webhook registered at the Pi with a push every 2 s: pushes arrive; the CPU time of the task `ha_webhook` per push over 4 pushes is the baseline |
| H2 | a member of 10 levels added to the config (within the compare's bound of 12): the config is taken, the member is sent once and then left out of the pushes, and a push costs no more than the baseline plus 300 ms |
| H3 | a member of 18 levels: the cost per push stays at the baseline. **A firmware whose pushes get slower fails here and nothing deeper is sent.** Past the compare's bound a member counts as changed, so it goes out with every push (checked) |
| H4 | a member of 22 levels (the config as a whole has 23, the parser reads 24): the same; a config of 25 levels is refused (400) |
| H9 | the Automate config is back byte for byte, the stored cars' files have the names and sizes they had, the webhook is removed, the receiver stopped |
| L9 | the document is put back as found (one restart), nothing pending; the webhook's settings as found (a registration leaves its interval there); the boot count moved by the planned restarts only, no unexpected reset, no new E line of `settings_manager`, `api_http`, `http_server_manager` or `ha_webhooks`, the stack headroom of `httpd` and `ha_webhook`, the internal heap floor |

## Records

**2026-12-03, before the change, measured by hand** (firmware `dcdeac0` plus the uncommitted work of that day, image `96616a1f...`):

| Levels of the document | The same document saved a second time |
|---|---|
| 12 | 0.07 s |
| 14 | 0.14 s |
| 16 | 0.39 s |
| 18 | 1.25 s |
| 20 | 4.78 s |

A factor of 1.95 per level over the last two steps (30 levels: about 1.1 hours at that rate). With the 18-level document stored and the unit restarted, `GET /api/settings/mdns_manager` took 1.27 to 1.28 s (0.075 s as found) and the list of all components 1.29 s. The stack of `httpd`: 8412 B of headroom as found, 1900 B after texts of up to 140 levels, 64.0 B per level between 40 and 140. The probing stopped there: no text deeper than 140 levels was sent to that firmware.

**2026-12-03 23:30, the stage on that same firmware: `NESTING FAIL`, as it has to be.** `S1 a document of 13 levels is refused with the reason` failed (`HTTP 200 {"changed":true}`), `S1 nothing of it is stored` failed, the bench stopped there and put the document back (one restart, no unexpected reset). Report `test-reports/2026-12-03_2330_nesting.md`.

**2026-12-03 23:33, the build with both bounds and the manager's own compare (image `c51268e8...`, uncommitted): `NESTING PASS`, 20 checks, 2 planned restarts, 20 s.** 13 levels refused in 88 ms. 24 levels read and refused by the settings bound, 25 levels refused by the parser. The four deep texts answered 400 in 54 to 73 ms each, the headroom of `httpd` 8972 B before and after them. 12 levels taken in 464 ms (the write), the same document again `changed:false` in 55 ms. After the restart the component's settings in 91 ms, the list in 79 ms, nothing pending. The backup refused with `{"error":"backup rejected","errors":{"mdns_manager":"settings nested deeper than 12 levels"},"skipped":[]}`. Headroom of `httpd` at the end 8460 B, internal heap floor 47436 B. Report `test-reports/2026-12-03_2333_nesting.md`.

Beside it on the same build: the settings sweep (`python tools\testbench\system\settings_sweep_bench.py`, every key of every settings group saved, refused and compared): `SETTINGS SWEEP PASS`, 44 components, 316 keys, 630 refusals, 209 keys round-tripped. The host tests of `settings_manager`: 68 of 68.

**2026-12-03 23:53, the push legs on that build (`c51268e8...`, the push still on the library's compare): `NESTING FAIL`, as it has to be.** The settings and parser legs passed. H1: 42 ms of CPU per push. H2 (10 levels): 47 ms, the member sent once. H3 (18 levels): **643 ms of CPU per push**, and the member was left out of the pushes (the library's compare called it equal, after that walk). The bench stopped there and put the config, the webhook and its settings back. Report `test-reports/2026-12-03_2353_nesting.md`.

**2026-12-03 23:59, the build with the compare replaced in the push and the dongle sync (image `1322e2b1...`, uncommitted): `NESTING PASS`, 38 checks, 2 planned restarts, 71 s.** The settings and parser legs as above. The push: 41 ms of CPU per push as found, 41 ms with a member of 10 levels (sent once, then left out), 43 ms with 18 levels and 43 ms with 22 levels (sent with every push), a config of 25 levels refused (`not a JSON object`). Headroom at the end: `httpd` 7872 B, `ha_webhook` 11240 B; internal heap floor 46348 B. The image holds no `cJSON_Compare` (the linker's symbol list). Report `test-reports/2026-12-03_2359_nesting.md`. The host tests of `settings_manager`: 68 of 68 (`2026-12-03_2355`).

## Traps

- **Never send a deeper text by hand to a firmware from before the change.** About 170 levels overflow the web server's stack there, and nothing reports it. The bench's order (S1 first, stop when the unit takes it) exists for that reason.
- **The stack headroom is the lowest value since the boot.** On a unit that was probed with deep texts earlier in the same boot, N0 already reads the low value and P2 cannot see a new low. The record above started from a fresh boot (8972 B).
- **The settings route answers `body is not JSON` for a text that parses but is no object too.** So the bench tells the two bounds apart with objects: at 24 levels the answer is the settings manager's own message, at 25 it is the parser's.
- The bench's key (`zz_nesting_bench` in `mdns_manager`) is no schema key, which is the point: only a key no schema describes may hold a nested value. A run that died with the key stored is put right by the next run: N0 fails, and the restore runs.
- **H0 fails on a unit that has a webhook registered.** The push legs register their own and remove it; they do not run over a registration they would have to put back. Remove it, or run without `--pi`.
- The cost per push is the task's CPU time (`/api/status/tasks`, `runtime_us`) over 4 pushes, read between pushes: a push in flight at a reading moves the figure by a quarter of one push at most. The limit is the baseline plus 300 ms; the fault it guards against starts at twice that (18 levels) and doubles per level.
- The limit is the firmware's (`sdkconfig`), not the component's: a component's own test app or host test builds cJSON with the library's default of 1000 unless it takes the firmware's `sdkconfig.defaults`.
