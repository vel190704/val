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


class Privacy(Strict):
    """`hide_non_friends`: anyone not on the roster as a friend (enemies, randoms, unknown chat
    senders) is shown as "Teammate"/"Enemy"/"Player" (`rename`) or with a blurred name (`blur`)
    in chat cards, dialogue cards and speaker tags. Names inside the gameplay picture need a
    blur_box."""

    hide_non_friends: bool = False
    mode: Literal["rename", "blur"] = "rename"
