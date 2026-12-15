# AnySMS for Home Assistant

Custom integration for the [AnySMS HTTP gateway](https://www.any-sms.info/). It sends a
notification as an SMS ([API description](https://www.any-sms.biz/docs/any_sms_gateway.pdf)).

## Requirements

An [AnySMS account](https://www.any-sms.info/anmelden.php) with credit and the gateway password.

## Installation

HACS: add this repository as a custom repository (category integration), install, restart Home Assistant.
Manually: copy `custom_components/anysms` into your `custom_components` folder and restart.

## Setup

Settings → Devices & services → Add integration → AnySMS. One entry per recipient.

| Field | Description |
| :---- | :---------- |
| Customer number | your AnySMS customer id |
| Gateway password | password of the HTTP gateway |
| Gateway | SMS route 20, 28 or 29 (see the AnySMS price list) |
| Sender | up to 16 digits or 11 characters |
| Recipient | mobile number in international format, e.g. `0049176…` |

The account is checked with the gateway's test mode, nothing is sent.

## Usage

Each entry creates a notify entity:

```yaml
action: notify.send_message
target:
  entity_id: notify.00491760000000
data:
  message: Hello world
```

Messages over 160 characters (70 with non-ASCII characters) are sent as concatenated SMS.
If the gateway refuses a message (no credit, spam block, ...), the action fails with the gateway error code.

## Upgrading from 0.0.x

The YAML platform `notify: - platform: anysms` and the action `notify.anysms` are gone.
Remove the YAML block, add the integration in the UI and switch automations to `notify.send_message`.
