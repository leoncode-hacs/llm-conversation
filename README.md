# LeonCode LLM Conversation

`LeonCode LLM Conversation` is a Home Assistant custom integration for Assist.
It connects Home Assistant to an OpenAI-compatible endpoint with a configurable
Base URL and supports both the Responses API and Chat Completions.

The integration is a conversation agent, not a Home Assistant add-on or app. It
does not provide speech-to-text or text-to-speech. Select your existing STT and
TTS integrations in the same Assist pipeline.

## Requirements

- Home Assistant 2026.8.0 or newer
- An OpenAI-compatible HTTP endpoint and API key
- A model that supports the selected API mode and, for control, function tools

## Installation with HACS

1. Open HACS in Home Assistant.
2. Add `https://github.com/leoncode-hacs/llm-conversation` as a custom repository
   of type **Integration**.
3. Install **LeonCode LLM Conversation** and restart Home Assistant.
4. Add the integration under **Settings → Devices & services**.

## Endpoint and profiles

The main config entry contains the endpoint name, API key, and complete Base URL.
The integration normalizes a trailing slash but never appends `/v1`. For an
OpenAI-compatible gateway such as OmniRoute, copy the exact Base URL supplied by
the provider and enter the provider's model identifier in the conversation
profile.

On startup, the integration makes a best-effort request to the standard
`/models` endpoint. OmniRoute and other enriched catalogs can provide model
names and capabilities such as reasoning support, available reasoning-effort
levels, and whether sampling parameters are supported. If the endpoint is
missing, restricted, or incomplete, model IDs remain editable as free text and
the profile continues to work without catalog discovery.

Saving an endpoint does not call the model. Each endpoint starts with one
conversation profile, and more profiles can be added as config subentries. A
profile selects:

- model and API mode (`Responses API` or `Chat Completions`);
- system instructions and output limits;
- optional `temperature` and `top_p`, reasoning effort, and the maximum
  tool-loop count;
- native Home Assistant Assist tools;
- optional allowlisted Home Assistant services;
- an optional real connection test before saving.

The connection test sends a minimal request without tools and may incur provider
costs. Sampling parameters are disabled by default because reasoning and Codex
models commonly reject them. They are sent only when explicitly enabled and
the loaded model catalog does not mark them unsupported. If a provider still
returns an explicit `Unsupported parameter` error for `temperature`, `top_p`,
or reasoning effort, the integration removes only that optional parameter and
retries the request.

Reasoning effort defaults to **Automatic**, which sends no explicit value and
lets the provider or model choose its default. The Responses API receives
`reasoning: {effort: ...}` while Chat Completions receives
`reasoning_effort`. Not every provider or model supports every effort level.

## Assist pipeline

After setup, select the profile's conversation entity as the conversation agent
in an Assist pipeline. Choose STT and TTS providers separately. Native Assist
tools are enabled by default and remain the preferred way to control exposed
lights, query state, manage to-do or shopping lists, use timers, and access new
tools added by Home Assistant.

Only entities exposed to Assist are available to native Assist tools. Configure
exposure under **Settings → Voice assistants → Expose**.

## Allowlisted service tools

General service tools are disabled by default. When enabled, every permitted
service is configured as an exact domain/service pair. Wildcards are not
supported. For example, create two rules in the profile editor equivalent to:

```yaml
- domain: light
  service: turn_on
  allow_targetless: false
  require_confirmation: false

- domain: notify
  service: mobile_app
  allow_targetless: true
  require_confirmation: true
```

Each service becomes a separate model tool such as
`ha_service_light_turn_on`. Home Assistant's registered service schema validates
the arguments. Targeted calls are rejected unless every resolved entity is
exposed to Assist. Services without a target are rejected unless their rule has
`allow_targetless` enabled.

## Confirmations and security

Allowlisted service calls require confirmation by default. A request is first
validated and stored only in memory, bound to the endpoint, profile,
conversation, and Home Assistant user. It expires after two minutes and can be
used only once. The confirmation tool is not available during the model turn
that creates the pending action; only a later user message can confirm it.

Native Assist tools are not wrapped in this extra confirmation layer and retain
Home Assistant's normal exposure and intent behavior.

## People and personal areas

Each conversation profile can contain an explicit list of people. A person maps
one Home Assistant user account to a name exposed to the model and, optionally,
one personal Home Assistant area. Only accounts configured in this list are ever
identified to the model. Unconfigured accounts such as wall tablets and displays
remain anonymous even if their Home Assistant user has a recognizable account
name.

For example, map the Home Assistant user for Jan to the model name `Jan` and the
area `Jan's Zimmer`. The prompt then receives the sanitized variables
`user_name` and `user_area`, and the model is instructed to interpret phrases
such as "mein Zimmer" as the exact configured area when calling native Assist
tools. The area still has to exist and the target entities still have to be
exposed to Assist.

## Anonymous device locations

Technical Home Assistant users for wall tablets and displays can be assigned a
fixed area separately from people. For example, map the user `kuechetablet` to
the Home Assistant area `Küche`. The account remains anonymous: the model does
not receive the technical account name and `user_name` stays empty. It receives
`Küche` as `user_area` and `device` as `user_area_type` instead.

This lets a local request such as "Mach das Licht aus" or "Schalte hier das
Licht aus" use the exact area `Küche`. A device location is not a personal room,
so phrases such as "mein Zimmer" are not interpreted as belonging to an unknown
person. One Home Assistant user cannot be configured as both a person and a
device location in the same profile. Areas and target entities remain subject
to Home Assistant's normal Assist exposure rules.

The integration does not expose shell commands, files, templates, SQL, arbitrary
HTTP requests, free-form provider headers, or free-form provider JSON. API keys
are stored as password fields and are never deliberately included in logs or
provider error messages.

## Development

```bash
python -m compileall custom_components
ruff check .
pytest
```

## Versions, updates, and downgrades

Published versions use semantic versioning. The GitHub release tag, the
integration version in `manifest.json`, and the project version in
`pyproject.toml` must always match:

```text
GitHub release: v0.4.0
manifest.json:  0.4.0
pyproject.toml: 0.4.0
```

HACS uses published GitHub releases for updates. To install an older available
version, open the integration in HACS, choose the download/redownload action,
and select the desired release. Restart Home Assistant after changing versions.

For maintainers, merge and validate a version bump first, then create and push
the matching `vMAJOR.MINOR.PATCH` tag. The release workflow verifies the version
files and publishes the GitHub release. User-visible changes belong in
`CHANGELOG.md` before the tag is created.

## License

Copyright 2026 LeonCode contributors.

Licensed under the Apache License, Version 2.0. See `LICENSE`.
