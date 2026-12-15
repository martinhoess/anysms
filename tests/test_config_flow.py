"""Config, reauth, options and recipient flows; YAML import."""

from __future__ import annotations

import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.anysms.api import DOMAIN

from .conftest import ACCOUNT, NOTIFY, OPTIONS, RECIPIENT, SENSOR, reply, sends

USER = {**ACCOUNT, **OPTIONS}


async def _submit(hass: HomeAssistant, data: dict):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_create_account(hass: HomeAssistant, aioclient_mock) -> None:
    """Account checked with test=1 only; balance sensor appears, no recipient yet."""
    reply(aioclient_mock)
    result = await _submit(hass, USER)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "AnySMS 100000"
    assert {k: result["data"][k] for k in ACCOUNT} == ACCOUNT
    assert result["data"]["webhook_id"]
    assert result["options"] == OPTIONS
    query = sends(aioclient_mock)[0]
    assert query["test"] == "1" and "nummer" not in query
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR).state == "18.22"

    reply(aioclient_mock)
    result = await _submit(hass, USER)
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("text", "error"),
    [("err:-1\n", "invalid_auth"), ("err:-2\n", "invalid_ip"), ("<html>", "cannot_connect")],
)
async def test_gateway_errors(hass: HomeAssistant, aioclient_mock, text, error) -> None:
    """Gateway answers map to form errors."""
    reply(aioclient_mock, text)
    result = await _submit(hass, USER)
    assert result["errors"] == {"base": error}


async def test_invalid_sender(hass: HomeAssistant, aioclient_mock) -> None:
    """Sender longer than 11 characters and not all digits is refused before any request."""
    reply(aioclient_mock)
    result = await _submit(hass, {**USER, "sender": "Home Assistant"})
    assert result["errors"] == {"sender": "invalid_sender"}
    assert aioclient_mock.call_count == 0


async def test_add_and_change_recipient(hass: HomeAssistant, aioclient_mock, entry) -> None:
    """Recipient subentry: normalised number, duplicate refused, reconfigure renames."""
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "recipient"), context={"source": "user"})
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Handy", "recipient": "abc"})
    assert result["errors"] == {"recipient": "invalid_recipient"}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Handy", "recipient": "+49 177 0000000"})
    assert result["errors"] == {"recipient": "already_configured"}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Handy", "recipient": "+49 176 1111111"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"recipient": "00491761111111"}
    await hass.async_block_till_done()
    assert hass.states.get("notify.handy") is not None

    sub = next(s for s in entry.subentries.values() if s.title == "Handy")
    result = await entry.start_subentry_reconfigure_flow(hass, sub.subentry_id)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Handy 2", "recipient": "0049176/1111112"})
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[sub.subentry_id].data == {"recipient": "00491761111112"}


async def test_options(hass: HomeAssistant, aioclient_mock, entry) -> None:
    """Gateway, sender and status report; form shows where to enter the webhook."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["description_placeholders"]["path"] == "api/webhook/hook123"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"gateway": 28, "sender": "Auto", "status_report": True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"gateway": 28, "sender": "Auto", "status_report": True}


async def test_reauth(hass: HomeAssistant, aioclient_mock, entry) -> None:
    """Rejected key on send starts reauth; new key is checked and stored."""
    reply(aioclient_mock, "err:-1\n")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("notify", "send_message", {"entity_id": NOTIFY, "message": "ON"}, blocking=True)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {"api_key": "new"})
    assert result["errors"] == {"base": "invalid_auth"}
    reply(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {"api_key": "new"})
    assert result["reason"] == "reauth_successful"
    assert entry.data["api_key"] == "new"


@pytest.mark.parametrize(
    ("balance", "reauth"), [("<status><error>1</error></status>", True), ("<html>", False)]
)
async def test_balance_failure_keeps_sending(hass: HomeAssistant, aioclient_mock, balance, reauth) -> None:
    """balance.php failing only makes the sensor unavailable; error 1 = wrong key starts reauth."""
    reply(aioclient_mock, balance=balance)
    result = await _submit(hass, USER)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(result["result"].entry_id)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert hass.states.get(SENSOR).state == "unavailable"
    flows = [f["context"]["source"] for f in hass.config_entries.flow.async_progress()]
    assert flows == (["reauth"] if reauth else [])


async def test_yaml_import(hass: HomeAssistant, aioclient_mock) -> None:
    """Old notify platform becomes account + recipient; repair issue says remove YAML."""
    reply(aioclient_mock)
    yaml = {"platform": DOMAIN, "name": "anysms", "client_id": 100000, "api_key": "secret",
            "code": 28, "sender": "0176000000", "recipient": "+49 177 0000000"}
    assert await async_setup_component(hass, "notify", {"notify": [yaml]})
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.options == {"gateway": 28, "sender": "0176000000"}
    sub = next(iter(entry.subentries.values()))
    assert (sub.title, sub.data) == ("anysms", {"recipient": RECIPIENT})
    assert ir.async_get(hass).async_get_issue("homeassistant", f"deprecated_yaml_{DOMAIN}")
    assert hass.states.get("notify.anysms") is not None


async def test_yaml_import_two_blocks(hass: HomeAssistant, aioclient_mock) -> None:
    """0.0.x: one block per recipient; both end up in one entry, old default sender works."""
    reply(aioclient_mock)
    base = {"platform": DOMAIN, "client_id": 100000, "api_key": "secret"}
    blocks = [{**base, "name": "one", "recipient": "0049170000001"}, {**base, "name": "two", "recipient": "0049170000002"}]
    assert await async_setup_component(hass, "notify", {"notify": blocks})
    await hass.async_block_till_done()
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert entry.options["sender"] == "hass"
    assert sorted(s.title for s in entry.subentries.values()) == ["one", "two"]
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"yaml_import_failed_100000_{blocks[0]['recipient']}")


async def test_yaml_import_national_number(hass: HomeAssistant, aioclient_mock) -> None:
    """A block with a national number is reported, not silently dropped, whatever the order."""
    reply(aioclient_mock)
    base = {"platform": DOMAIN, "client_id": 100000, "api_key": "secret"}
    blocks = [{**base, "name": "ok", "recipient": RECIPIENT}, {**base, "name": "bad", "recipient": "0170000001"}]
    assert await async_setup_component(hass, "notify", {"notify": blocks})
    await hass.async_block_till_done()
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert [s.title for s in entry.subentries.values()] == ["ok"]
    assert ir.async_get(hass).async_get_issue(DOMAIN, "yaml_import_failed_100000_0170000001")


@pytest.mark.parametrize("line", ["recipient: +491770000000", "recipient: 00436601234567"])
async def test_yaml_import_unquoted_number(hass: HomeAssistant, aioclient_mock, line) -> None:
    """Unquoted numbers become ints (+ lost, 0… octal); refused with a hint instead of guessed."""
    from homeassistant.util.yaml import parse_yaml

    reply(aioclient_mock)
    yaml = {"platform": DOMAIN, "client_id": 100000, "api_key": "secret", **parse_yaml(line)}
    assert isinstance(yaml["recipient"], int)
    assert await async_setup_component(hass, "notify", {"notify": [yaml]})
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries(DOMAIN)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"yaml_import_failed_100000_{yaml['recipient']}")
    assert issue.translation_placeholders["reason"] == "quote_recipient"


async def test_yaml_import_failure_issue_per_block(hass: HomeAssistant, aioclient_mock) -> None:
    """A good block clears only its own old failure issue, not that of a bad block."""
    ir.async_create_issue(hass, DOMAIN, f"yaml_import_failed_100000_{RECIPIENT}", is_fixable=False,
                          severity=ir.IssueSeverity.WARNING, translation_key="yaml_import_failed")
    reply(aioclient_mock)
    base = {"platform": DOMAIN, "client_id": 100000, "api_key": "secret"}
    blocks = [{**base, "recipient": "0170000002"}, {**base, "recipient": RECIPIENT}]
    assert await async_setup_component(hass, "notify", {"notify": blocks})
    await hass.async_block_till_done()
    issues = ir.async_get(hass)
    assert not issues.async_get_issue(DOMAIN, f"yaml_import_failed_100000_{RECIPIENT}")
    assert issues.async_get_issue(DOMAIN, "yaml_import_failed_100000_0170000002")


async def test_remove_recipient(hass: HomeAssistant, entry) -> None:
    """Removing a recipient removes its entity; the account stays loaded."""
    sub = next(iter(entry.subentries))
    assert hass.config_entries.async_remove_subentry(entry, sub)
    await hass.async_block_till_done()
    assert hass.states.get(NOTIFY) is None
    assert entry.state is config_entries.ConfigEntryState.LOADED


async def test_yaml_import_failed(hass: HomeAssistant, aioclient_mock) -> None:
    """Wrong key in YAML: no entry, own repair issue."""
    reply(aioclient_mock, "err:-1\n")
    yaml = {"platform": DOMAIN, "client_id": 100000, "api_key": "x", "sender": "a", "recipient": "0049177000000"}
    assert await async_setup_component(hass, "notify", {"notify": [yaml]})
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries(DOMAIN)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "yaml_import_failed_100000_0049177000000")
