"""
Host entrypoint for the trustless two-player Texas Hold'em mental poker demo.

Responsibilities:
- Start a Flask-SocketIO server to accept a single client.
- Generate host keypair and ordered deck; encrypt deck with host public key.
- Send encrypted deck to client for shuffle + client-layer encryption.
- Strip host layer to leave deck encrypted with client's key only.
- Perform dealing and reveal via blinded decryption requests to the client.

This is a runnable skeleton intended for local/LAN testing. It omits many
production features (timeouts, reconnection, robust error handling, etc.).
"""

from __future__ import annotations

import itertools
import logging
import threading
from typing import Dict, List, Tuple, Optional

from flask import Flask, request
from flask_socketio import SocketIO, emit, disconnect

from crypto_logic import (
    get_shared_prime,
    generate_keys,
    encrypt,
    decrypt,
    generate_blinding_factor,
    apply_blind,
    remove_blind,
)
from game_logic import (
    generate_ordered_deck,
    deal_from_top,
    int_to_card,
    initialize_betting,
    apply_player_action,
)


logging.basicConfig(level=logging.INFO)

app = Flask(__name__)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")


class HostState:
    def __init__(self) -> None:
        self.p: int = get_shared_prime()
        self.host_pub: int
        self.host_priv: int
        self.host_pub, self.host_priv = generate_keys(self.p)

        self.encrypted_deck_host_only: List[int] = []  # deck encrypted with host key only
        self.encrypted_deck_client_only: List[int] = []  # deck encrypted with client key only

        self.client_connected: bool = False
        self.client_sid: Optional[str] = None

        self.next_request_id = itertools.count(1)
        self.pending_unblinds: Dict[int, Tuple[int, str]] = {}
        # request_id -> (r_inv, purpose)

        self.lock = threading.Lock()

        # Persistent stacks across hands
        self.host_chips: int = 1000
        self.client_chips: int = 1000

        # Per-hand state
        self.in_hand: bool = False
        self.waiting_for_reveals: bool = False
        self.host_plain_hole: List[int] = []
        self.client_plain_hole: List[int] = []
        self.community_plain: List[int] = []  # as plain ints in order revealed
        self.current_deal_encrypted: Optional[object] = None
        self.betting_state = None

        # Track outstanding street reveal counts
        self.pending_flop: int = 0
        self.pending_turn: int = 0
        self.pending_river: int = 0

        # Input control
        self.input_thread: Optional[threading.Thread] = None
        self.awaiting_host_input: bool = False


state = HostState()


@app.route("/")
def index() -> str:
    return "PeerPoker Host is running. Connect a client to start."


@socketio.on("connect")
def on_connect():  # type: ignore[no-redef]
    sid = request.sid
    with state.lock:
        if state.client_sid is not None and state.client_sid != sid:
            # Enforce single client
            logging.info("Rejecting extra client connection while %s is connected", state.client_sid)
            disconnect()
            return
        state.client_sid = sid
        state.client_connected = True
        # Reset chips for new opponent
        state.host_chips = 1000
        state.client_chips = 1000
    logging.info("Client connected: preparing and sending encrypted deck for new hand")
    _begin_new_hand_shuffle()


@socketio.on("send_shuffled_deck_to_host")
def on_shuffled_deck(data):  # type: ignore[no-redef]
    """Receive doubly-encrypted (host+client) shuffled deck; strip host layer."""
    p = int(data["p"]) if "p" in data else state.p
    if p != state.p:
        logging.warning("Client used mismatched prime; ignoring")
        return
    doubly_encrypted = [int(x) for x in data["encrypted_deck"]]
    # Strip host layer -> leaves encryption by client's key only
    client_only = [decrypt(x, state.host_priv, state.p) for x in doubly_encrypted]
    state.encrypted_deck_client_only = client_only
    logging.info("Received shuffled deck and removed host layer. Starting deal...")
    _start_deal_sequence()


def _start_deal_sequence() -> None:
    # Reset per-hand containers
    with state.lock:
        state.in_hand = True
        state.waiting_for_reveals = False
        state.host_plain_hole = []
        state.client_plain_hole = []
        state.community_plain = []
        state.pending_flop = 0
        state.pending_turn = 0
        state.pending_river = 0

    # Deal 2-2-3-1-1 from top of the client-only-encrypted deck
    deck_copy = list(state.encrypted_deck_client_only)
    deal_state = deal_from_top(deck_copy)
    state.current_deal_encrypted = deal_state

    # Host needs to see host_hole via client's help (blinded decrypt)
    for idx, cipher in enumerate(deal_state.host_hole, start=1):
        request_id, blinded, _r_inv = _make_blinded_request(cipher, purpose=f"host_hole_{idx}")
        socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})

    # Send client's hole cards to the client so they can decrypt locally (host never learns them yet)
    socketio.emit("your_hole_cards", {"cards": [str(x) for x in deal_state.client_hole]})


def _make_blinded_request(ciphertext: int, purpose: str) -> tuple[int, int, int]:
    request_id = next(state.next_request_id)
    r, r_inv = generate_blinding_factor(state.p)
    blinded = apply_blind(ciphertext, r, state.p)
    with state.lock:
        state.pending_unblinds[request_id] = (r_inv, purpose)
    return request_id, blinded, r_inv


@socketio.on("decrypt_response")
def on_decrypt_response(data):  # type: ignore[no-redef]
    request_id = int(data["request_id"])
    value = int(data["value"])  # expected m^r
    with state.lock:
        info = state.pending_unblinds.pop(request_id, None)
    if info is None:
        logging.warning("Unexpected decrypt_response for request_id=%s", request_id)
        return
    r_inv, purpose = info
    plaintext = remove_blind(value, r_inv, state.p)

    # For demo: When a plaintext card becomes known, print and broadcast if community
    card_str = None
    try:
        if 1 <= plaintext <= 52:
            card_str = int_to_card(plaintext)
    except Exception:
        pass

    if purpose.startswith("host_hole_"):
        logging.info("Host hole revealed (%s): %s (value=%s)", purpose, card_str, plaintext)
        state.host_plain_hole.append(int(plaintext))
        if len(state.host_plain_hole) == 2:
            _maybe_begin_preflop_betting()
    elif purpose.startswith("flop_"):
        logging.info("Community revealed (%s): %s (value=%s)", purpose, card_str, plaintext)
        state.community_plain.append(int(plaintext))
        socketio.emit("community_card_revealed", {"spot": purpose, "value": int(plaintext), "label": card_str})
        state.pending_flop -= 1
        if state.pending_flop == 0:
            _start_next_betting_round("flop")
    elif purpose == "turn":
        logging.info("Community revealed (%s): %s (value=%s)", purpose, card_str, plaintext)
        state.community_plain.append(int(plaintext))
        socketio.emit("community_card_revealed", {"spot": purpose, "value": int(plaintext), "label": card_str})
        state.pending_turn -= 1
        if state.pending_turn == 0:
            _start_next_betting_round("turn")
    elif purpose == "river":
        logging.info("Community revealed (%s): %s (value=%s)", purpose, card_str, plaintext)
        state.community_plain.append(int(plaintext))
        socketio.emit("community_card_revealed", {"spot": purpose, "value": int(plaintext), "label": card_str})
        state.pending_river -= 1
        if state.pending_river == 0:
            _start_next_betting_round("river")
    elif purpose.startswith("client_showdown_"):
        # Revealed client hole at showdown
        logging.info("Client showdown card: %s (value=%s)", card_str, plaintext)
        state.client_plain_hole.append(int(plaintext))
        if len(state.client_plain_hole) == 2:
            _finish_showdown()
    else:
        logging.info("Decrypted (%s): value=%s", purpose, plaintext)


@socketio.on("disconnect")
def on_disconnect():  # type: ignore[no-redef]
    sid = request.sid
    with state.lock:
        if state.client_sid == sid:
            logging.info("Client disconnected. Resetting server state.")
            state.client_sid = None
            state.client_connected = False
            state.in_hand = False
            state.encrypted_deck_host_only = []
            state.encrypted_deck_client_only = []
            state.betting_state = None
            state.host_plain_hole = []
            state.client_plain_hole = []
            state.community_plain = []


@socketio.on("player_action")
def on_player_action(data):  # type: ignore[no-redef]
    player = data.get("player")
    action = data.get("action")
    amount = int(data.get("amount", 0) or 0)
    if not state.in_hand or state.betting_state is None:
        return
    try:
        result, next_stage = apply_player_action(state.betting_state, player, action, amount)
    except Exception as e:
        emit("action_rejected", {"reason": str(e)})
        return

    _broadcast_state_update()

    if result == "continue":
        _maybe_prompt_next_actor()
        return
    if result == "round_end":
        # Reveal next street or showdown
        if next_stage in ("flop", "turn", "river"):
            _reveal_street(next_stage)
        elif next_stage == "showdown":
            _begin_showdown()
        return
    if result == "hand_end":
        _award_pot_on_fold(player)
        _schedule_next_hand()
        return


def _begin_new_hand_shuffle() -> None:
    # Prepare ordered deck and encrypt with host public key
    ordered_deck = generate_ordered_deck()
    state.encrypted_deck_host_only = [encrypt(card, state.host_pub, state.p) for card in ordered_deck]
    payload = {
        "p": str(state.p),
        "host_pub": str(state.host_pub),
        "encrypted_deck": [str(x) for x in state.encrypted_deck_host_only],
    }
    socketio.emit("send_encrypted_deck_to_client", payload)


def _maybe_begin_preflop_betting() -> None:
    # Initialize betting with current stacks and blinds
    if state.betting_state is None:
        state.betting_state = initialize_betting(state.host_chips, state.client_chips)
    _broadcast_state_update()
    _maybe_prompt_next_actor()


def _start_next_betting_round(street: str) -> None:
    # Betting stage is already updated by game_logic._advance_round
    _broadcast_state_update()
    _maybe_prompt_next_actor()


def _reveal_street(street: str) -> None:
    from game_logic import DealState  # import type only for hints
    deal_state = state.current_deal_encrypted
    if deal_state is None:
        return
    if street == "flop":
        state.pending_flop = 3
        for i, cipher in enumerate(deal_state.flop, start=1):
            request_id, blinded, _ = _make_blinded_request(cipher, purpose=f"flop_{i}")
            socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})
    elif street == "turn":
        state.pending_turn = 1
        cipher = deal_state.turn[0]
        request_id, blinded, _ = _make_blinded_request(cipher, purpose="turn")
        socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})
    elif street == "river":
        state.pending_river = 1
        cipher = deal_state.river[0]
        request_id, blinded, _ = _make_blinded_request(cipher, purpose="river")
        socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})


def _broadcast_state_update() -> None:
    b = state.betting_state
    if b is None:
        return
    payload = {
        "pot": b.pot,
        "stage": b.stage,
        "to_act": b.to_act,
        "host": {"stack": b.host.stack, "current_bet": b.host.current_bet},
        "client": {"stack": b.client.stack, "current_bet": b.client.current_bet},
    }
    socketio.emit("state_update", payload)
    logging.info(
        "Stage=%s Pot=%s | Host stack=%s bet=%s | Client stack=%s bet=%s | to_act=%s",
        b.stage,
        b.pot,
        b.host.stack,
        b.host.current_bet,
        b.client.stack,
        b.client.current_bet,
        b.to_act,
    )


def _maybe_prompt_next_actor() -> None:
    b = state.betting_state
    if b is None or b.to_act is None:
        return
    if b.to_act == "client":
        # Notify client it's their turn
        from game_logic import legal_actions
        actions = legal_actions(b)
        socketio.emit("your_turn", {"player": "client", "legal_actions": actions, "stage": b.stage})
    elif b.to_act == "host":
        _prompt_host_for_action()


def _prompt_host_for_action() -> None:
    if state.awaiting_host_input:
        return
    state.awaiting_host_input = True

    def _input_loop():
        try:
            while True:
                print("Your action (host) [fold|check|call|bet X|raise X]:", end=" ")
                line = input().strip()
                if not line:
                    continue
                parts = line.split()
                act = parts[0].lower()
                amt = 0
                if len(parts) > 1:
                    try:
                        amt = int(parts[1])
                    except Exception:
                        print("Invalid amount; try again.")
                        continue
                data = {"player": "host", "action": act, "amount": amt}
                try:
                    on_player_action(data)  # reuse same handler
                    break
                except Exception as e:
                    print(f"Action error: {e}")
                    continue
        finally:
            state.awaiting_host_input = False

    state.input_thread = threading.Thread(target=_input_loop, daemon=True)
    state.input_thread.start()


def _begin_showdown() -> None:
    # Ask client to reveal their two hole cards via blinded decrypt
    deal_state = state.current_deal_encrypted
    if deal_state is None:
        return
    for idx, cipher in enumerate(deal_state.client_hole, start=1):
        request_id, blinded, _ = _make_blinded_request(cipher, purpose=f"client_showdown_{idx}")
        socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})


def _finish_showdown() -> None:
    # Use evaluator to decide winner and award pot
    from game_logic import evaluate_winner
    winner = evaluate_winner(state.host_plain_hole, state.client_plain_hole, state.community_plain)
    b = state.betting_state
    if b is None:
        return
    if winner == "host":
        state.host_chips = b.host.stack + b.pot
        state.client_chips = b.client.stack
    else:
        state.client_chips = b.client.stack + b.pot
        state.host_chips = b.host.stack
    socketio.emit("hand_result", {"result": "showdown", "winner": winner, "host_chips": state.host_chips, "client_chips": state.client_chips})
    logging.info("Showdown winner: %s | New stacks -> Host: %s, Client: %s", winner, state.host_chips, state.client_chips)
    _schedule_next_hand()


def _award_pot_on_fold(folding_player: str) -> None:
    b = state.betting_state
    if b is None:
        return
    winner = "client" if folding_player == "host" else "host"
    if winner == "host":
        state.host_chips = b.host.stack + b.pot
        state.client_chips = b.client.stack
    else:
        state.client_chips = b.client.stack + b.pot
        state.host_chips = b.host.stack
    socketio.emit("hand_result", {"result": "fold", "winner": winner, "host_chips": state.host_chips, "client_chips": state.client_chips})
    logging.info("%s folded. %s wins the pot. Stacks -> Host: %s, Client: %s", folding_player, winner, state.host_chips, state.client_chips)


def _schedule_next_hand() -> None:
    # Reset per-hand state and begin new shuffle
    state.in_hand = False
    state.betting_state = None
    state.host_plain_hole = []
    state.client_plain_hole = []
    state.community_plain = []
    state.encrypted_deck_host_only = []
    state.encrypted_deck_client_only = []
    state.current_deal_encrypted = None
    socketio.start_background_task(_begin_new_hand_shuffle)


if __name__ == "__main__":
    print("Starting PeerPoker host on 0.0.0.0:5000 ...")
    socketio.run(app, host="0.0.0.0", port=5000)


