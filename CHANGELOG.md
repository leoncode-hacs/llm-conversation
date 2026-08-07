# Changelog

All notable changes to LeonCode LLM Conversation are documented here. Releases
follow semantic versioning.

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
