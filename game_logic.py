"""
Game state and dealing logic for two-player Texas Hold'em.

This module is agnostic to networking. It tracks the ordered deck, shuffling,
and mapping between numeric card identifiers and human-readable strings.

Numeric cards are represented by integers 1..52 inclusive. Mapping:
  - Suits (by group of 13): 0: Clubs (C), 1: Diamonds (D), 2: Hearts (H), 3: Spades (S)
  - Ranks within each suit: 0..12 correspond to 2,3,4,5,6,7,8,9,T,J,Q,K,A
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import List, Optional


RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "T", "J", "Q", "K", "A"]
SUITS = ["C", "D", "H", "S"]


def int_to_card(value: int) -> str:
    if not (1 <= value <= 52):
        raise ValueError("Card value must be in 1..52")
    value0 = value - 1
    suit = SUITS[value0 // 13]
    rank = RANKS[value0 % 13]
    return f"{rank}{suit}"


def generate_ordered_deck() -> List[int]:
    return list(range(1, 53))


def shuffle_in_place(deck: List[int], seed: int | None = None) -> None:
    rng = random.Random(seed)
    rng.shuffle(deck)


@dataclass
class DealState:
    host_hole: List[int] = field(default_factory=list)  # encrypted values
    client_hole: List[int] = field(default_factory=list)  # encrypted values
    flop: List[int] = field(default_factory=list)  # encrypted values
    turn: List[int] = field(default_factory=list)  # encrypted values
    river: List[int] = field(default_factory=list)  # encrypted values


def deal_from_top(deck: List[int]) -> DealState:
    """Deal 2-2-3-1-1 from the top of the deck. Mutates the given deck."""
    state = DealState()
    # Hole cards
    state.host_hole = [deck.pop(0), deck.pop(0)]
    state.client_hole = [deck.pop(0), deck.pop(0)]
    # Community
    state.flop = [deck.pop(0), deck.pop(0), deck.pop(0)]
    state.turn = [deck.pop(0)]
    state.river = [deck.pop(0)]
    return state


# --- Betting skeleton (placeholders for future expansion) ---


@dataclass
class PlayerState:
    name: str
    stack: int
    current_bet: int = 0
    has_folded: bool = False


@dataclass
class BettingState:
    host: PlayerState
    client: PlayerState
    pot: int = 0
    small_blind: int = 10
    big_blind: int = 20
    to_act: Optional[str] = None  # "host" or "client"
    last_aggressor: Optional[str] = None


def initialize_betting(starting_stack: int = 1000) -> BettingState:
    """Initialize a fresh betting state with default blinds."""
    host = PlayerState(name="host", stack=starting_stack)
    client = PlayerState(name="client", stack=starting_stack)
    state = BettingState(host=host, client=client)
    # Post blinds
    host.current_bet = state.small_blind
    host.stack -= state.small_blind
    client.current_bet = state.big_blind
    client.stack -= state.big_blind
    state.pot = state.small_blind + state.big_blind
    state.to_act = "host"
    return state


def apply_player_action(betting: BettingState, player: str, action: str, amount: int = 0) -> None:
    """Placeholder to mutate betting state.

    - player: "host" or "client"
    - action: one of "fold", "call", "check", "bet", "raise"
    - amount: optional integer chips for bet/raise

    This skeleton is non-operative; expand with full rules as needed.
    """
    # Intentionally minimal; does not enforce rules. Extend per your needs.
    _ = (betting, player, action, amount)
    return


