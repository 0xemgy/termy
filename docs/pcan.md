# PCAN: facts and measurements

Measured on 2026-12-02 with two classic PCAN-USB adapters unless another source is given. The design that follows from
it is in [architecture.md](architecture.md) §4.

## API and adapters

| Question | Result |
|---|---|
| Installed API | `PCANBasic.dll` 4.7.1.818, driver `PCAN_USB.sys` 4.4.0 |
| Python binding | python-can 4.6.1 loads the DLL and reads its version |
| Channel enumeration | `PCAN_ATTACHED_CHANNELS` returns OK with 0 channels when no adapter is connected, and lists both when connected |
| Channel condition | `PCAN_CHANNEL_CONDITION` reports an unplugged channel as unavailable |
| Data per channel | Channel, device name, device ID, part number, FD capability, condition |
| Connected adapters | 2 × PCAN-USB (IPEH-002021/002022), device IDs 1 and 255, both without FD |
| Channel numbers | Not stable: ID 1 was `PCAN_USBBUS1` and became `PCAN_USBBUS2` after both adapters were plugged in again. In this document `PCAN_USBBUS1` is ID 1 and `PCAN_USBBUS2` is ID 255 |
| PCAN nets | None of the net functions checked is exported; see ADR-003 |

## Bus measurements

Both adapters on one bus with 120 Ω, 500 kbit/s unless stated, python-can 4.6.1.

| Test | Result |
|---|---|
| Payload lengths 0 to 8, standard and extended IDs up to 0x1FFFFFFF | All arrive, with the same length and ID type (IDs: five values) |
| A 25-byte VT100 text in 8-byte frames | Reassembled exactly |
| 1 Mbit/s, 30,000 frames of 8 B, sender and reader in one process | All in order, 60 kB/s, 25 % of one core (both sides together) |
| 500 kbit/s, 10,000 frames | All in order, 31 kB/s |
| Closing while the reader waits | 195 ms with a 100 ms timeout |
| Channel open in another program | Condition "occupied" in the list; opening fails with the misleading text "not been initialized", and the first owner keeps working |
| Own frames | Not echoed by default. With echo switched on they come back **even if nobody acknowledges**, so echo doesn't prove delivery |
| Unknown bitrate (123456) | Accepted without error, runs at 500 kbit/s |
| Nobody acknowledges | `send()` succeeds; about 3,000 error frames/s; status BUSHEAVY |
| ... then a second node appears (BUSHEAVY stays although all was delivered) | **All 20 queued frames are delivered.** `Reset()` does not discard them; closing and reopening does |
| Wrong bitrate on one side | Bus-off about 1 s later; status stays BUSOFF after `Reset()`; reopening recovers. Once the other side was corrected, 29 of the 30 pending frames were still delivered |
| Status messages (type 0x80, ID 0x001, 4 bytes) | Delivered by python-can as normal data; gone with status frames switched off |
| Receiver doesn't read for 12 s | The oldest 32,705 frames are kept, later ones lost; `recv` raises twice ("read too late"), then works again |
| Sending 60,000 frames without pause | 18,940 fail with "transmit queue is full" |

## Error frames and bus load

| Test | Result |
|---|---|
| Data of an error frame | 4 bytes; byte 3 is the RX and byte 4 the TX error counter |
| Error frames without a receiver | 3,000 to 12,000 per second, depending on bitrate and reader; python-can needs up to 47 % of a core to read them |
| Bus load | PCAN-Basic has no parameter for it |
| Computed frame length | 113, 127, 126 and 115 bits for four payloads; the mean of the receiver's time stamps gives the same |
| Time stamps | Resolution about 43 µs |

## Bus-off

| Observation | Evidence |
|---|---|
| Different bitrates on one bus cause bus-off only sometimes, and on either side | 250 kbit/s, 1 Mbit/s and 125 kbit/s against 500 kbit/s |
| The status stays BUSOFF, but the controller recovers by itself: it receives again and sends the waiting frames (17 to 30 of 30) | Auto-reset was off |
| Closing and reopening the channel leaves bus-off | Worked whenever the controller had recovered before, on `PCAN_USBBUS1` |
| **Not always:** `PCAN_USBBUS2` (device ID 255) stayed at BUSOFF after it was closed at the moment of bus-off | Reopening, waiting, `CAN_Reset`, auto-reset, another bitrate and 3,600 good frames did not help. It received, but PCAN-Basic refused to send |
| Shutting down the PC and plugging the adapters in again freed it: status OK, frames in both directions | Not known which of the two did it |
| Staying open until the reset does not prevent it: ID 255 stayed stuck in that variant, too, after 27 of 30 waiting frames had been sent before the reset | 500 kbit/s against 1 Mbit/s, one trial |
| ID 1 recovers by reopening, also when it was closed at the moment of bus-off | One trial with termy's own code: bus-off after 0.5 s, sending refused, none of 30 waiting frames arrived, OK after the reset, the next frame arrived |
| **Likely cause: reopening resets the controller of ID 1, but not that of ID 255.** After an unacknowledged frame, the TX error counter of ID 255 survives reopening (134, status BUSHEAVY), that of ID 1 does not (0, OK) | Both adapters tested the same way. It is the likely reason why only ID 255 gets stuck. ID 255 got stuck again in the same trial, where it disturbed the bus |
| `PCAN_HARD_RESET_STATUS` (46, [PEAK](https://www.peak-system.com/documentation/API/PCAN-Basic.Net/html/062ab300-4119-112f-9588-84eb9703774c.htm)), which makes `CAN_Reset` reset the hardware | Rejected with ILLPARAMTYPE by both adapters (API 4.7.1, driver 4.4.0) |

## Unacknowledged frames

| Observation | Evidence |
|---|---|
| Reopening discards waiting frames on both adapters | Hardware test: 10 frames without receiver, none arrived after it appeared |
| A leftover counter needs about 100 own frames to leave BUSHEAVY | ID 255: 94 to 102 frames |
| So a high counter alone does not show that a frame is failing | termy also requires continuing error frames |

## Termy over CAN
Both adapters, demo device on one, termy on the other, 500 kbit/s: 20,000 bytes and commands in both directions without
loss, with standard and extended identifiers. `flood 100` (100 kB) took 3.1 s at 98 % bus load, without overruns.

## Unplugging

Both adapters unplugged one after the other while ID 1 was connected with termy's own code and nothing was sent.

| Observation | Evidence |
|---|---|
| The status becomes 0x1400 | On both adapters |
| termy closes the connection with a message; sending is refused | About 0.2 s after the adapter left the list |
| **The remaining adapter is renumbered at once.** ID 1 was listed as `PCAN_USBBUS1` while it was still open as `PCAN_USBBUS2` | Its connection stayed open until it was unplugged itself |
| The device ID can be read without opening the channel, and while it is open | On both adapters |
| Plugging in again frees ID 255 from bus-off | Status 0x18 before, 0x0 after; the PC was not shut down |

## Not tested
- Anything with the real device.
