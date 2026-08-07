"""Sanitized per-turn person identity and anonymous device-area context."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar

from .const import (
    CONF_AREA_ID,
    CONF_DEVICE_LOCATIONS,
    CONF_PERSON_NAME,
    CONF_PERSONS,
    CONF_USER_ID,
)


@dataclass(frozen=True, slots=True)
class PersonContext:
    """One explicitly configured person exposed to the model."""

    name: str
    preferred_area: str | None


@dataclass(frozen=True, slots=True)
class ConversationIdentity:
    """A sanitized person and area context safe to expose to the model."""

    user_name: str | None
    preferred_area: str | None
    persons: tuple[PersonContext, ...] = ()
    area_source: str | None = None


async def async_resolve_conversation_identity(
    hass: HomeAssistant,
    context: Context | None,
    options: dict[str, Any],
) -> ConversationIdentity:
    """Resolve an optional person or anonymous device area for one request."""
    current_user_id = context.user_id if context else None
    current_person: PersonContext | None = None
    device_area: str | None = None
    persons: list[PersonContext] = []
    area_reg = ar.async_get(hass)
    for configured_person in options.get(CONF_PERSONS, []):
        if not isinstance(configured_person, dict):
            continue
        raw_person_name = configured_person.get(CONF_PERSON_NAME)
        person_name = (
            "" if raw_person_name is None else str(raw_person_name).strip()
        )
        if not person_name:
            continue
        preferred_area: str | None = None
        raw_area_id = configured_person.get(CONF_AREA_ID)
        area_id = "" if raw_area_id is None else str(raw_area_id).strip()
        if area_id and (area := area_reg.async_get_area(area_id)):
            preferred_area = area.name
        person = PersonContext(person_name, preferred_area)
        persons.append(person)
        if configured_person.get(CONF_USER_ID) == current_user_id:
            current_person = person

    if current_person is None:
        for configured_location in options.get(CONF_DEVICE_LOCATIONS, []):
            if not isinstance(configured_location, dict):
                continue
            if configured_location.get(CONF_USER_ID) != current_user_id:
                continue
            raw_area_id = configured_location.get(CONF_AREA_ID)
            area_id = "" if raw_area_id is None else str(raw_area_id).strip()
            if area_id and (area := area_reg.async_get_area(area_id)):
                device_area = area.name
            break

    # Only explicitly configured people are exposed to the model. All other Home
    # Assistant accounts, including tablet and display accounts, stay anonymous.
    # A separately configured technical account may still provide an area context.
    return ConversationIdentity(
        current_person.name if current_person else None,
        current_person.preferred_area if current_person else device_area,
        tuple(persons),
        (
            "personal"
            if current_person and current_person.preferred_area
            else "device"
            if device_area
            else None
        ),
    )


def prepare_identity_prompt(
    prompt: str, identity: ConversationIdentity
) -> str:
    """Inject sanitized prompt variables and identity guidance."""
    user_name = (
        "none"
        if identity.user_name is None
        else json.dumps(identity.user_name, ensure_ascii=False)
    )
    preferred_area = (
        "none"
        if identity.preferred_area is None
        else json.dumps(identity.preferred_area, ensure_ascii=False)
    )
    persons = json.dumps(
        [
            {
                "name": person.name,
                **(
                    {"area": person.preferred_area}
                    if person.preferred_area is not None
                    else {}
                ),
            }
            for person in identity.persons
        ],
        ensure_ascii=False,
    )
    area_source = (
        "none"
        if identity.area_source is None
        else json.dumps(identity.area_source, ensure_ascii=False)
    )
    return f"""{{% set user_name = {user_name} %}}
{{% set user_area = {preferred_area} %}}
{{% set user_area_type = {area_source} %}}
{{% set persons = {persons} %}}
{prompt}

{{% if persons %}}
Ausdrücklich konfigurierte Personen und ihre persönlichen Bereiche:
{{% for person in persons %}}
- {{{{ person.name }}}}
  {{%- if person.area is defined %}}: {{{{ person.area }}}}{{% endif %}}
{{% endfor %}}
Nutze diese Zuordnungen für namentliche Anfragen. Die Liste sagt nicht automatisch,
welche Person gerade spricht.
{{% endif %}}
{{% if user_name %}}
Die aktuelle menschliche Person ist {{{{ user_name }}}}.
{{% if user_area %}}
Der bevorzugte persönliche Bereich dieser Person ist {{{{ user_area }}}}.
Interpretiere Formulierungen wie „mein Zimmer“, „in meinem Zimmer“, "my room" oder
"in my room" als genau diesen Home-Assistant-Bereich und übergib seinen exakten
Namen an native Home-Assistant-Werkzeuge, wenn es zur Anfrage passt.
{{% endif %}}
{{% else %}}
Die Identität der aktuellen menschlichen Person ist unbekannt. Ein technisches Tablet-
oder Display-Konto könnte die Anfrage senden. Sprich die Person nicht mit dem Namen
eines technischen Kontos an und rate nicht, wer die Person ist.
{{% if user_area and user_area_type == "device" %}}
Die Anfrage stammt von einem anonymen, ortsgebundenen Gerät im Home-Assistant-Bereich
{{{{ user_area }}}}. Dieser Bereich ist nur der Standort des Eingabegeräts und keine
persönliche Raumzuordnung. Beziehe lokale oder nicht näher eingegrenzte Anweisungen wie
„Mach das Licht aus“, „Schalte hier das Licht aus“, „in diesem Raum“, "turn off the
lights" oder "in this room" auf genau diesen Bereich und übergib seinen exakten Namen
an native Home-Assistant-Werkzeuge, wenn es zur Anfrage passt. Deute „mein Zimmer“
nicht als persönlichen Bereich einer unbekannten Person.
{{% endif %}}
{{% endif %}}"""
