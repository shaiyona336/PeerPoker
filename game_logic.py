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
from typing import List, Optional, Tuple, Dict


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
    stage: str = "preflop"  # one of: preflop, flop, turn, river, showdown, hand_over
    min_raise: int = 20
    checked_once: bool = False


def initialize_betting(host_stack: int, client_stack: int, small_blind: int = 10, big_blind: int = 20) -> BettingState:
    """Initialize a fresh betting state with blinds posted and preflop to act set.

    Returns a new `BettingState`. Stacks are set to the provided chip counts.
    """
    host = PlayerState(name="host", stack=host_stack)
    client = PlayerState(name="client", stack=client_stack)
    state = BettingState(host=host, client=client, small_blind=small_blind, big_blind=big_blind)
    # Post blinds
    host.current_bet = small_blind
    host.stack -= small_blind
    client.current_bet = big_blind
    client.stack -= big_blind
    state.pot = small_blind + big_blind
    state.to_act = "host"  # heads-up: small blind acts first preflop
    state.stage = "preflop"
    state.min_raise = big_blind
    return state


def get_players(betting: BettingState) -> Dict[str, PlayerState]:
    return {"host": betting.host, "client": betting.client}


def legal_actions(betting: BettingState) -> List[str]:
    players = get_players(betting)
    to_act = betting.to_act
    if to_act is None:
        return []
    actor = players[to_act]
    other = players["client" if to_act == "host" else "host"]
    to_call = other.current_bet - actor.current_bet
    actions: List[str] = []
    if to_call <= 0:
        actions.append("check")
        if actor.stack > 0:
            actions.append("bet")
    else:
        if actor.stack >= to_call:
            actions.append("call")
        else:
            actions.append("call")  # treated as all-in call
        if actor.stack > to_call:
            actions.append("raise")
    actions.append("fold")
    return actions


def apply_player_action(betting: BettingState, player: str, action: str, amount: int = 0) -> Tuple[str, Optional[str]]:
    """Apply a player action to the betting state.

    Returns (result, next_stage_if_any)
    - result: one of "continue", "round_end", "hand_end"
    - next_stage_if_any: when result == "round_end", indicates next street or "showdown"
    """
    assert player in ("host", "client"), "player must be 'host' or 'client'"
    assert betting.to_act == player, "Not this player's turn"

    players = get_players(betting)
    actor = players[player]
    other = players["client" if player == "host" else "host"]

    to_call = max(other.current_bet - actor.current_bet, 0)

    act = action.lower()
    if act == "fold":
        actor.has_folded = True
        betting.to_act = None
        return "hand_end", None

    if act == "check":
        if to_call != 0:
            raise ValueError("Cannot check when facing a bet")
        if betting.checked_once:
            betting.to_act = None
            return _advance_round(betting)
        else:
            betting.checked_once = True
            betting.to_act = other.name
            return "continue", None

    if act == "call":
        call_amount = min(to_call, actor.stack)
        actor.stack -= call_amount
        actor.current_bet += call_amount
        betting.pot += call_amount
        # Preflop special case: SB (host) completes, BB still has option
        if (
            betting.stage == "preflop"
            and betting.last_aggressor is None
            and player == "host"
        ):
            betting.to_act = other.name  # big blind option
            betting.checked_once = True  # next check ends the round
            return "continue", None
        betting.to_act = None
        betting.last_aggressor = None
        # Equalized -> round ends
        return _advance_round(betting)

    if act in ("bet", "raise"):
        # Determine min raise
        min_raise_size = betting.min_raise
        if act == "bet" and to_call != 0:
            raise ValueError("Cannot bet when facing a bet; must call or raise")
        if amount <= 0:
            raise ValueError("Bet/Raise amount must be positive")
        # For raise, amount is the raise increment; for bet, amount is the bet size from zero
        target = actor.current_bet + to_call + amount if act == "raise" else amount
        # Ensure sufficient chips
        invest = target - actor.current_bet
        invest = min(invest, actor.stack)
        if act == "raise" and amount < min_raise_size and invest == (to_call + amount):
            raise ValueError("Raise must be at least the minimum raise size")
        # Apply chips
        actor.stack -= invest
        actor.current_bet += invest
        betting.pot += invest
        betting.last_aggressor = actor.name
        betting.min_raise = max(betting.min_raise, invest - to_call)
        betting.to_act = other.name
        return "continue", None

    raise ValueError(f"Unknown action: {action}")


def _advance_round(betting: BettingState) -> Tuple[str, Optional[str]]:
    """Called when a betting round equalizes (call/check-check). Progress street or showdown.

    Resets per-street bets and sets next actor appropriately.
    """
    # Reset per-street bets
    betting.host.current_bet = 0
    betting.client.current_bet = 0
    betting.last_aggressor = None
    betting.min_raise = betting.big_blind
    betting.checked_once = False

    if betting.stage == "preflop":
        betting.stage = "flop"
        betting.to_act = "client"  # heads-up: big blind acts first postflop
        return "round_end", "flop"
    if betting.stage == "flop":
        betting.stage = "turn"
        betting.to_act = "client"
        return "round_end", "turn"
    if betting.stage == "turn":
        betting.stage = "river"
        betting.to_act = "client"
        return "round_end", "river"

    # River complete -> showdown
    betting.stage = "showdown"
    betting.to_act = None
    return "round_end", "showdown"


# --- Hand evaluation ---

try:
    from deuces import Evaluator, Card as DeucesCard  # type: ignore
except Exception:  # pragma: no cover - soft dependency
    Evaluator = None
    DeucesCard = None


def _int_to_deuces_str(value: int) -> str:
    label = int_to_card(value)
    rank = label[0]
    suit = label[1]
    suit_map = {"C": "c", "D": "d", "H": "h", "S": "s"}
    return f"{rank}{suit_map[suit]}"


def evaluate_winner(host_cards: List[int], client_cards: List[int], community_cards: List[int]) -> str:
    """Return "host" or "client" who wins at showdown using Deuces evaluator.

    If evaluator unavailable, defaults to tie-breaking by max card value (for demo purposes).
    """
    if Evaluator is None or DeucesCard is None:
        host_best = max(host_cards + community_cards)
        client_best = max(client_cards + community_cards)
        return "host" if host_best >= client_best else "client"

    evaluator = Evaluator()
    def to_cards(hand: List[int]) -> List[int]:
        return [DeucesCard.new(_int_to_deuces_str(v)) for v in hand]

    host_score = evaluator.evaluate(to_cards(host_cards), to_cards(community_cards))
    client_score = evaluator.evaluate(to_cards(client_cards), to_cards(community_cards))
    # Lower score is better in Deuces
    return "host" if host_score <= client_score else "client"



