"""Short-lived, conversation-bound service confirmations."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from time import monotonic
from typing import Any

from homeassistant.core import Context

from .const import CONFIRMATION_TTL_SECONDS


@dataclass(frozen=True, slots=True)
class PendingAction:
    """An action waiting for a later user turn."""

    token: str
    entry_id: str
    profile_id: str
    conversation_id: str
    user_id: str | None
    domain: str
    service: str
    service_data: dict[str, Any]
    created_at: float

    @property
    def expired(self) -> bool:
        """Return whether this action has expired."""
        return monotonic() - self.created_at > CONFIRMATION_TTL_SECONDS


class ConfirmationStore:
    """Keep pending actions in memory only."""

    def __init__(self) -> None:
        self._actions: dict[str, PendingAction] = {}

    def create(
        self,
        *,
        entry_id: str,
        profile_id: str,
        conversation_id: str,
        context: Context | None,
        domain: str,
        service: str,
        service_data: dict[str, Any],
    ) -> PendingAction:
        """Create or replace the pending action for a conversation/profile."""
        self._purge_expired()
        self.cancel(
            entry_id=entry_id,
            profile_id=profile_id,
            conversation_id=conversation_id,
            context=context,
        )
        action = PendingAction(
            token=secrets.token_urlsafe(18),
            entry_id=entry_id,
            profile_id=profile_id,
            conversation_id=conversation_id,
            user_id=context.user_id if context else None,
            domain=domain,
            service=service,
            service_data=dict(service_data),
            created_at=monotonic(),
        )
        self._actions[action.token] = action
        return action

    def consume(
        self,
        token: str,
        *,
        entry_id: str,
        profile_id: str,
        conversation_id: str,
        context: Context | None,
    ) -> PendingAction | None:
        """Consume a matching, unexpired action exactly once."""
        action = self._actions.get(token)
        if action is None or action.expired:
            self._actions.pop(token, None)
            return None
        if not self._matches(
            action,
            entry_id=entry_id,
            profile_id=profile_id,
            conversation_id=conversation_id,
            context=context,
        ):
            return None
        self._actions.pop(token, None)
        return action

    def get_by_token(
        self,
        token: str,
        *,
        entry_id: str,
        profile_id: str,
        conversation_id: str,
        context: Context | None,
    ) -> PendingAction | None:
        """Return one matching, unexpired action without consuming it."""
        action = self._actions.get(token)
        if action is None or action.expired:
            self._actions.pop(token, None)
            return None
        if not self._matches(
            action,
            entry_id=entry_id,
            profile_id=profile_id,
            conversation_id=conversation_id,
            context=context,
        ):
            return None
        return action

    def get(
        self,
        *,
        entry_id: str,
        profile_id: str,
        conversation_id: str,
        context: Context | None,
    ) -> PendingAction | None:
        """Return a matching pending action without consuming it."""
        self._purge_expired()
        return next(
            (
                action
                for action in self._actions.values()
                if self._matches(
                    action,
                    entry_id=entry_id,
                    profile_id=profile_id,
                    conversation_id=conversation_id,
                    context=context,
                )
            ),
            None,
        )

    def cancel(
        self,
        *,
        entry_id: str,
        profile_id: str,
        conversation_id: str,
        context: Context | None,
    ) -> bool:
        """Cancel matching actions."""
        removed = False
        for token, action in list(self._actions.items()):
            if self._matches(
                action,
                entry_id=entry_id,
                profile_id=profile_id,
                conversation_id=conversation_id,
                context=context,
            ):
                self._actions.pop(token, None)
                removed = True
        return removed

    def clear_profile_entry(self, entry_id: str) -> None:
        """Clear all actions belonging to an unloaded endpoint."""
        for token, action in list(self._actions.items()):
            if action.entry_id == entry_id:
                self._actions.pop(token, None)

    def _purge_expired(self) -> None:
        for token, action in list(self._actions.items()):
            if action.expired:
                self._actions.pop(token, None)

    @staticmethod
    def _matches(
        action: PendingAction,
        *,
        entry_id: str,
        profile_id: str,
        conversation_id: str,
        context: Context | None,
    ) -> bool:
        return (
            action.entry_id == entry_id
            and action.profile_id == profile_id
            and action.conversation_id == conversation_id
            and action.user_id == (context.user_id if context else None)
        )
