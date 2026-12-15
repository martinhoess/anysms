# AnySMS for Home Assistant

Custom integration for the [AnySMS HTTP gateway](https://www.any-sms.info/)
([API description](https://www.any-sms.biz/docs/any_sms_gateway.pdf)).

- notify entity per fixed recipient (`notify.send_message`)
- action `anysms.send_sms` to any number, sender, gateway and status report selectable
- sensor with the account balance
- optional delivery status reports as event `anysms_status`
- sent SMS (event `anysms_sent`) and status reports in the activity log of the account device

## Requirements

An [AnySMS account](https://www.any-sms.info/anmelden.php) with credit and its API key
(customer area → Zugangsdaten; not the login password).

<!-- ha-marketplace:exclude-start -->
## Installation

Requires Home Assistant 2026.12 or later.

Marketplace: Settings → Marketplace → add this repository as a custom repository (type integration),
install, restart Home Assistant.
Manually: copy `custom_components/anysms` into your `custom_components` folder and restart.
<!-- ha-marketplace:exclude-end -->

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
  status_report: true # optional, default from the account options
response_variable: sms  # msgid, price, balance
```

Messages over 160 characters are sent as concatenated SMS. Text in the GSM alphabet (letters A–Z, digits, German umlauts and ß, €, brackets) goes out as a normal SMS; € and `[ ] { } \ ^ ~ |` count as two characters. Any other character (°, ✓, emoji) switches the SMS to Unicode, which holds 70 characters, and an emoji takes two of them.
If the gateway refuses a message (no credit, spam block, ...), the action fails with the gateway error code.

## Delivery status reports

AnySMS can report whether an SMS reached the phone. It calls a URL of yours for every report, and
this integration receives it with a Home Assistant webhook. Requirements:

- Home Assistant reachable from the internet, e.g. Home Assistant Cloud (Nabu Casa) or your own domain

AnySMS has no API to set the URL, so this is a one-time manual step in the AnySMS customer area:

1. In Home Assistant open the AnySMS entry → **Configure**. The dialog shows scheme, domain, port and
   script path for your installation. Tick **Request status report** and save.
2. AnySMS customer area → **Einstellung Ihres Servers**: choose `https` (not `http`: port 443 only speaks HTTPS), enter the domain without path
   (e.g. `abc123.ui.nabu.casa`) and port `443`, **Serverdaten speichern**.
3. Same page → **Notify: Weiterleitung des Statusberichts** → *Script-Details*: enter the path shown in
   step 1, `api/webhook/<id>` (no leading `/`), **Notifydaten speichern**.
4. Optional: **Testaufruf auf eigenes Script durchführen** there. Home Assistant fires an `anysms_status`
   event (Developer tools → Events → listen to `anysms_status`).

Every report fires the event `anysms_status`:

| Field | Value |
| :---- | :---- |
| `config_entry_id` | AnySMS account entry |
| `device_id` | device of the AnySMS account |
| `msgid` | message id, also returned by `anysms.send_sms` |
| `recipient` | number the SMS went to |
| `status` | `delivered`, `buffered` or `failed` |
| `time` | time reported by the gateway (Unix time) |
| `text` | status text of the gateway |
| `test` | `true` for the test call from the customer area |

Every sent SMS fires the event `anysms_sent` with `config_entry_id`, `device_id`, `recipient`, `msgid` and `price`.
Both events carry the context of the action that sent the SMS (the status report via its `msgid`, as long as Home Assistant
has not restarted or reloaded the integration in between), so the activity log shows the automation or user behind them under "What happened".

The webhook id works like a password: whoever knows it can fire fake `anysms_status` events, nothing else.

## Upgrading from 0.0.x

The YAML platform `notify: - platform: anysms` is imported once into an entry with one recipient; a repair
issue then asks you to remove the YAML block. Until the YAML block is removed, Home Assistant logs "Failed to initialize notification service anysms"
at every start; that is expected. The action `notify.anysms` is gone: switch automations to
`notify.send_message` with the new entity.

## Upgrading from 0.1.0

Requires Home Assistant 2026.12 or later from 0.3.0 on.

0.1.0 entries (one per recipient) are not migrated. Delete them and set the account up again.
