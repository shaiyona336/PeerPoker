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

from flask import Flask
from flask_socketio import SocketIO, emit

from crypto_logic import (
    get_shared_prime,
    generate_keys,
    encrypt,
    decrypt,
    generate_blinding_factor,
    apply_blind,
    remove_blind,
)
from game_logic import generate_ordered_deck, deal_from_top, int_to_card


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


state = HostState()


@app.route("/")
def index() -> str:
    return "PeerPoker Host is running. Connect a client to start."


@socketio.on("connect")
def on_connect():  # type: ignore[no-redef]
    with state.lock:
        state.client_connected = True
        state.client_sid = state.client_sid or None
    logging.info("Client connected: preparing and sending encrypted deck")

    # Prepare ordered deck and encrypt with host public key
    ordered_deck = generate_ordered_deck()
    state.encrypted_deck_host_only = [encrypt(card, state.host_pub, state.p) for card in ordered_deck]

    payload = {
        "p": str(state.p),
        "host_pub": str(state.host_pub),
        "encrypted_deck": [str(x) for x in state.encrypted_deck_host_only],
    }
    emit("send_encrypted_deck_to_client", payload)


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
    # Deal 2-2-3-1-1 from top of the client-only-encrypted deck
    deck_copy = list(state.encrypted_deck_client_only)
    deal_state = deal_from_top(deck_copy)

    # Host needs to see host_hole via client's help (blinded decrypt)
    for idx, cipher in enumerate(deal_state.host_hole, start=1):
        request_id, blinded, r_inv = _make_blinded_request(cipher, purpose=f"host_hole_{idx}")
        socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})

    # Send client's hole cards to the client so they can decrypt locally (host never learns them)
    socketio.emit("your_hole_cards", {"cards": [str(x) for x in deal_state.client_hole]})

    # Prepare to reveal community with blinded decrypts, sequentially
    for i, cipher in enumerate(deal_state.flop, start=1):
        request_id, blinded, r_inv = _make_blinded_request(cipher, purpose=f"flop_{i}")
        socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})

    for cipher, tag in [(deal_state.turn[0], "turn"), (deal_state.river[0], "river")]:
        request_id, blinded, r_inv = _make_blinded_request(cipher, purpose=tag)
        socketio.emit("decrypt_request", {"request_id": request_id, "value": str(blinded)})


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
    elif purpose.startswith("flop_") or purpose in {"turn", "river"}:
        logging.info("Community revealed (%s): %s (value=%s)", purpose, card_str, plaintext)
        socketio.emit("community_card_revealed", {"spot": purpose, "value": int(plaintext), "label": card_str})
    else:
        logging.info("Decrypted (%s): value=%s", purpose, plaintext)


if __name__ == "__main__":
    print("Starting PeerPoker host on 0.0.0.0:5000 ...")
    socketio.run(app, host="0.0.0.0", port=5000)


