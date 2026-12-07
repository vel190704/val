"""Match roster: who played which agent. Player identity != agent identity != POV (rule 1)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from studio.schema.base import Id, Strict


class RosterPlayer(Strict):
    player_id: Id
    username: str = Field(min_length=1, max_length=64, description="in-game name, e.g. Name#TAG")
    agent_id: str = Field(pattern=r"^[a-z0-9_]+$", description="agent slug, e.g. jett, kayo")
    is_friend: bool = True
    team: Literal["ally", "enemy"] = "ally"


class Roster(Strict):
    match_id: Id | None = None
    players: list[RosterPlayer] = Field(default_factory=list)
