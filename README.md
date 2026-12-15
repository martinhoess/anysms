# AnySMS for Home Assistant

Custom integration for the [AnySMS HTTP gateway](https://www.any-sms.info/)
([API description](https://www.any-sms.biz/docs/any_sms_gateway.pdf)).

- notify entity per fixed recipient (`notify.send_message`)
- action `anysms.send_sms` to any number, sender and gateway selectable
- sensor with the account balance
- optional delivery status reports as event `anysms_status`

## Requirements

An [AnySMS account](https://www.any-sms.info/anmelden.php) with credit and its API key
(customer area → Zugangsdaten; not the login password).

## Installation

HACS: add this repository as a custom repository (category integration), install, restart Home Assistant.
Manually: copy `custom_components/anysms` into your `custom_components` folder and restart.

## Setup

Settings → Devices & services → Add integration → AnySMS.

| Field | Description |
| :---- | :---------- |
| Customer number | your AnySMS customer id |
| API key | API key of the HTTP interface |
| Default gateway | SMS route 20, 28 or 29 (see the AnySMS price list) |
| Default sender | up to 16 digits or 11 characters |

The account is checked with the gateway's test mode, nothing is sent. Gateway and sender can be changed
later in the options. If the gateway rejects the API key, Home Assistant asks for a new one.

Then add recipients to the entry (**Add recipient**): a name and a number in international format
(`+49176…` or `0049176…`). Each recipient gets a notify entity named after it.

## Usage

```yaml
action: notify.send_message
target:
  entity_id: notify.car_heater
data:
  message: "ON"
```

Any number, optionally with another sender or gateway:

```yaml
action: anysms.send_sms
data:
  config_entry_id: <AnySMS entry>
  recipient: "+49176123456789"
  message: Hello world
  sender: Home        # optional
  gateway: "28"       # optional
response_variable: sms  # msgid, price, balance
```

Messages over 160 characters (70 with non-ASCII characters) are sent as concatenated SMS.
If the gateway refuses a message (no credit, spam block, ...), the action fails with the gateway error code.

## Delivery status reports

Only for gateways 10, 11, 20, 21, 28 and 30, and Home Assistant must be reachable from the internet
(e.g. Home Assistant Cloud). Enable **Request status report** in the options; the options dialog shows what
to enter in the AnySMS customer area (server domain and port, script path `api/webhook/<id>`).
Every report fires the event `anysms_status`:

| Field | Value |
| :---- | :---- |
| `msgid` | message id, also returned by `anysms.send_sms` |
| `recipient` | number, if the SMS was sent since the last restart |
| `status` | `delivered`, `buffered` or `failed` |
| `time` | time reported by the gateway |

## Upgrading from 0.0.x

The YAML platform `notify: - platform: anysms` is imported once into an entry with one recipient; a repair
issue then asks you to remove the YAML block. Until the YAML block is removed, Home Assistant logs "Failed to initialize notification service anysms"
at every start; that is expected. The action `notify.anysms` is gone: switch automations to
`notify.send_message` with the new entity.

## Upgrading from 0.1.0

0.1.0 entries (one per recipient) are not migrated. Delete them and set the account up again.
