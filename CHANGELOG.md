# Changelog

All notable changes to LeonCode LLM Conversation are documented here. Releases
follow semantic versioning.

## 0.4.0 - 2026-08-07

### Added

- Separate per-profile device-location mappings for technical Home Assistant
  users such as wall tablets and displays.
- Anonymous area context for local commands: a mapping such as
  `kuechetablet` to `Küche` lets a command such as "Mach das Licht aus" target
  the exact configured area without identifying the account as a person.
- Sanitized `user_area_type` prompt variable distinguishing `personal` from
  `device` area context.

### Security

- Device-location mappings never expose the technical Home Assistant account
  name to the model and never create a person identity.
- The same Home Assistant user cannot be configured as both a person and a
  device location in one profile.

## 0.3.0 - 2026-08-07

### Added

- Explicit per-profile people configuration mapping a Home Assistant user to a
  model-facing name and an optional personal Home Assistant area.
- Sanitized `user_name` and `user_area` prompt variables for configured people.
- Personal-area guidance so phrases such as "mein Zimmer" use the exact mapped
  area with native Assist tools.

### Security

- Only explicitly configured people are identified to the model. All other
  accounts, including tablet and display accounts, remain anonymous.

## 0.2.1 - 2026-08-07

### Fixed

- Omit empty optional arguments from native Home Assistant intent tool calls so
  providers that emit values such as `floor: ""` no longer cause an
  `InvalidSlotInfo` error.
- Keep empty values unchanged for custom tools and allowlisted service tools,
  where they may be intentional.

## 0.2.0 - 2026-08-07

### Added

- Best-effort model discovery through the OpenAI-compatible `/models` endpoint.
- OmniRoute capability support for model names, reasoning availability,
  reasoning-effort levels, and sampling compatibility.
- Configurable reasoning effort for Responses API and Chat Completions.
- Model dropdown with free-text fallback for hidden or undiscoverable models.

### Changed

- Temperature and Top P are now individually opt-in and disabled by default.
- Existing profiles no longer send their legacy default sampling values unless
  explicitly enabled after the update.

### Fixed

- Suppress sampling parameters when catalog metadata marks them unsupported.
- Retry once after a provider explicitly rejects a known optional parameter,
  removing only the rejected optional parameter from the retried request.

## 0.1.1 - 2026-08-07

### Fixed

- Accept Home Assistant number-selector values stored as floating-point numbers
  for maximum tool iterations and maximum output tokens.
- Persist integer-only profile options as integers when profiles are saved.

### Changed

- Add automated checks that release tags match both version files.
- Complete HACS repository validation metadata and brand assets.

## 0.1.0 - 2026-08-07

### Added

- Initial LeonCode LLM Conversation integration.
- OpenAI-compatible Responses API and Chat Completions support.
- Multiple Assist conversation profiles per endpoint.
- Native Home Assistant Assist tools and allowlisted service tools.
- Memory-only confirmation flow for protected service calls.
