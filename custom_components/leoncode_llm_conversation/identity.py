"""Sanitized per-turn user identity and personal area context."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar

from .const import (
    CONF_AREA_ID,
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
    """A human identity safe to expose to the model."""

    user_name: str | None
    preferred_area: str | None
    persons: tuple[PersonContext, ...] = ()


async def async_resolve_conversation_identity(
    hass: HomeAssistant,
    context: Context | None,
    options: dict[str, Any],
) -> ConversationIdentity:
    """Resolve a human user and optional preferred area for one request."""
    current_user_id = context.user_id if context else None
    current_person: PersonContext | None = None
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

    # Only explicitly configured people are exposed to the model. All other Home
    # Assistant accounts, including tablet and display accounts, stay anonymous.
    return ConversationIdentity(
        current_person.name if current_person else None,
        current_person.preferred_area if current_person else None,
        tuple(persons),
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
    return f"""{{% set user_name = {user_name} %}}
{{% set user_area = {preferred_area} %}}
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
{{% endif %}}"""
