"""Tests for explicit person context and personal areas."""

from homeassistant.core import Context
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import template

from custom_components.leoncode_llm_conversation.const import (
    CONF_AREA_ID,
    CONF_DEVICE_LOCATIONS,
    CONF_PERSON_NAME,
    CONF_PERSONS,
    CONF_USER_ID,
)
from custom_components.leoncode_llm_conversation.identity import (
    ConversationIdentity,
    PersonContext,
    async_resolve_conversation_identity,
    prepare_identity_prompt,
)


async def test_configured_person_has_name_and_personal_area(hass) -> None:
    """An explicitly configured account resolves to its model name and area."""
    area = ar.async_get(hass).async_create("Jan's Zimmer")
    identity = await async_resolve_conversation_identity(
        hass,
        Context(user_id="jan-user"),
        {
            CONF_PERSONS: [
                {
                    CONF_USER_ID: "jan-user",
                    CONF_PERSON_NAME: "Jan",
                    CONF_AREA_ID: area.id,
                }
            ]
        },
    )

    assert identity == ConversationIdentity(
        "Jan",
        "Jan's Zimmer",
        (PersonContext("Jan", "Jan's Zimmer"),),
        "personal",
    )


async def test_unconfigured_tablet_account_stays_anonymous(hass) -> None:
    """Technical and all other unconfigured accounts are not named to the model."""
    identity = await async_resolve_conversation_identity(
        hass,
        Context(user_id="kuechetablet"),
        {CONF_PERSONS: []},
    )

    assert identity == ConversationIdentity(None, None, ())


async def test_person_without_area_is_supported(hass) -> None:
    """A person's personal area is optional."""
    identity = await async_resolve_conversation_identity(
        hass,
        Context(user_id="anna-user"),
        {
            CONF_PERSONS: [
                {CONF_USER_ID: "anna-user", CONF_PERSON_NAME: "Anna"}
            ]
        },
    )

    assert identity == ConversationIdentity(
        "Anna", None, (PersonContext("Anna", None),)
    )


async def test_tablet_knows_configured_people_but_not_current_person(hass) -> None:
    """A tablet turn receives the roster without guessing who is speaking."""
    area = ar.async_get(hass).async_create("Jan's Zimmer")
    identity = await async_resolve_conversation_identity(
        hass,
        Context(user_id="kuechetablet"),
        {
            CONF_PERSONS: [
                {
                    CONF_USER_ID: "jan-user",
                    CONF_PERSON_NAME: "Jan",
                    CONF_AREA_ID: area.id,
                }
            ]
        },
    )

    assert identity == ConversationIdentity(
        None, None, (PersonContext("Jan", "Jan's Zimmer"),)
    )


async def test_configured_tablet_has_area_without_person_name(hass) -> None:
    """A fixed device location provides area context while staying anonymous."""
    area = ar.async_get(hass).async_create("Küche")
    identity = await async_resolve_conversation_identity(
        hass,
        Context(user_id="kuechetablet"),
        {
            CONF_PERSONS: [],
            CONF_DEVICE_LOCATIONS: [
                {CONF_USER_ID: "kuechetablet", CONF_AREA_ID: area.id}
            ],
        },
    )

    assert identity == ConversationIdentity(None, "Küche", (), "device")


def test_identity_prompt_overrides_home_assistant_user_name(hass) -> None:
    """The sanitized identity replaces Home Assistant's raw user name variable."""
    prompt = prepare_identity_prompt(
        "Sprich mit {{ user_name or 'unbekannt' }}.",
        ConversationIdentity(None, None),
    )
    rendered = template.Template(prompt, hass).async_render(
        {"user_name": "kuechetablet"}, parse_result=False
    )

    assert "Sprich mit unbekannt." in rendered
    assert "kuechetablet" not in rendered
    assert "Identität der aktuellen menschlichen Person ist unbekannt" in rendered


def test_identity_prompt_explains_my_room(hass) -> None:
    """A configured personal area is included with exact tool guidance."""
    prompt = prepare_identity_prompt(
        "Du sprichst mit {{ user_name }} in {{ user_area }}.",
        ConversationIdentity(
            "Jan",
            "Jan's Zimmer",
            (PersonContext("Jan", "Jan's Zimmer"),),
            "personal",
        ),
    )
    rendered = template.Template(prompt, hass).async_render({}, parse_result=False)

    assert "Du sprichst mit Jan in Jan's Zimmer." in rendered
    assert (
        "Der bevorzugte persönliche Bereich dieser Person ist Jan's Zimmer."
        in rendered
    )
    assert "Interpretiere Formulierungen wie „mein Zimmer“" in rendered
    assert "- Jan: Jan's Zimmer" in rendered


def test_identity_prompt_explains_anonymous_device_area(hass) -> None:
    """A device area applies to local commands but does not create a person."""
    prompt = prepare_identity_prompt(
        "Name={{ user_name or 'unbekannt' }}, Bereich={{ user_area }}.",
        ConversationIdentity(None, "Küche", (), "device"),
    )
    rendered = template.Template(prompt, hass).async_render(
        {"user_name": "kuechetablet"}, parse_result=False
    )

    assert "Name=unbekannt, Bereich=Küche." in rendered
    assert "kuechetablet" not in rendered
    assert "ortsgebundenen Gerät im Home-Assistant-Bereich\nKüche" in rendered
    assert "„Mach das Licht aus“" in rendered
    assert "Deute „mein Zimmer“\nnicht als persönlichen Bereich" in rendered
