"""
Client entrypoint for the trustless two-player Texas Hold'em mental poker demo.

Responsibilities:
- Connect to the host via python-socketio.
- Upon receiving host-encrypted deck, generate client keypair, shuffle, encrypt
  with client key, and return the doubly-encrypted deck.
- Service blinded decryption requests from the host to reveal host/comm cards
  without ever seeing the plaintext values.
- Locally decrypt and display the client's own two hole cards.
"""

from __future__ import annotations

import logging
from typing import List, Optional

import socketio

from crypto_logic import get_shared_prime, generate_keys, encrypt, decrypt
from game_logic import shuffle_in_place, int_to_card


logging.basicConfig(level=logging.INFO)


class ClientState:
    def __init__(self) -> None:
        self.p: int = get_shared_prime()
        self.client_pub: Optional[int] = None
        self.client_priv: Optional[int] = None

        self.connected: bool = False
        self.sio = socketio.Client()
        self.hole_cards_plain: Optional[list[int]] = None
        self.to_act: bool = False


state = ClientState()


@state.sio.event
def connect():
    state.connected = True
    logging.info("Connected to host. Waiting for deck...")


@state.sio.on("send_encrypted_deck_to_client")
def on_deck(data):
    p = int(data["p"])
    host_pub = int(data["host_pub"])  # Not needed further here; included for completeness
    if p != state.p:
        logging.warning("Mismatched prime from host; proceeding with host-provided p")
        state.p = p

    encrypted_deck = [int(x) for x in data["encrypted_deck"]]

    # Generate our keypair and apply shuffle + client encryption layer
    client_pub, client_priv = generate_keys(state.p)
    state.client_pub = client_pub
    state.client_priv = client_priv

    # Shuffle deck randomly
    shuffle_in_place(encrypted_deck)
    # Apply client encryption layer to each card
    doubly_encrypted = [encrypt(x, state.client_pub, state.p) for x in encrypted_deck]

    payload = {"p": str(state.p), "encrypted_deck": [str(x) for x in doubly_encrypted]}
    state.sio.emit("send_shuffled_deck_to_host", payload)
    logging.info("Sent shuffled + client-encrypted deck back to host")


@state.sio.on("decrypt_request")
def on_decrypt_request(data):
    if state.client_priv is None:
        logging.error("Client private key not initialized")
        return
    request_id = int(data["request_id"])
    value = int(data["value"])  # this is blinded: (m^b)^r
    # Remove client encryption layer: y = value^(b_inv) = m^r
    y = decrypt(value, state.client_priv, state.p)
    state.sio.emit("decrypt_response", {"request_id": request_id, "value": str(y)})


@state.sio.on("your_hole_cards")
def on_your_hole_cards(data):
    if state.client_priv is None:
        logging.error("Client private key not initialized")
        return
    encrypted_cards: List[int] = [int(x) for x in data["cards"]]
    plaintext = [decrypt(x, state.client_priv, state.p) for x in encrypted_cards]
    labels = []
    for v in plaintext:
        try:
            labels.append(int_to_card(v))
        except Exception:
            labels.append(f"?{v}")
    logging.info("Your hole cards: %s", " ".join(labels))
    print("Your hole cards:", " ".join(labels))
    state.hole_cards_plain = plaintext


@state.sio.on("community_card_revealed")
def on_community_revealed(data):
    spot = data.get("spot")
    label = data.get("label")
    value = data.get("value")
    logging.info("Community %s: %s (value=%s)", spot, label, value)
    print(f"Community {spot}: {label}")


@state.sio.on("state_update")
def on_state_update(data):
    stage = data.get("stage")
    pot = data.get("pot")
    to_act = data.get("to_act")
    host = data.get("host", {})
    client = data.get("client", {})
    print(f"Stage={stage} Pot={pot} | Host stack={host.get('stack')} bet={host.get('current_bet')} | Client stack={client.get('stack')} bet={client.get('current_bet')} | to_act={to_act}")


@state.sio.on("your_turn")
def on_your_turn(data):
    stage = data.get("stage")
    _prompt_for_action(stage)


@state.sio.on("action_rejected")
def on_action_rejected(data):
    reason = data.get("reason")
    print(f"Action rejected: {reason}")
    # Immediately reprompt
    _prompt_for_action(None)


@state.sio.on("hand_result")
def on_hand_result(data):
    result = data.get("result")
    winner = data.get("winner")
    host_chips = data.get("host_chips")
    client_chips = data.get("client_chips")
    print(f"Hand over by {result}. Winner: {winner}. Stacks -> Host: {host_chips}, Client: {client_chips}")


def _prompt_for_action(stage: Optional[str]):
    print("Your turn. Enter action [fold|check|call|bet X|raise X]:", end=" ")
    line = input().strip()
    if not line:
        _prompt_for_action(stage)
        return
    parts = line.split()
    act = parts[0].lower()
    amt = 0
    if len(parts) > 1:
        try:
            amt = int(parts[1])
        except Exception:
            print("Invalid amount. Try again.")
            _prompt_for_action(stage)
            return
    state.sio.emit("player_action", {"player": "client", "action": act, "amount": amt})


def main() -> None:
    print("Enter host address (e.g., 127.0.0.1:5000 or 192.168.1.10:5000):")
    addr = input("Host: ").strip()
    if ":" not in addr:
        addr = addr + ":5000"
    url = f"http://{addr}"
    print(f"Connecting to {url} ...")
    state.sio.connect(url, wait=True)
    try:
        state.sio.wait()
    except KeyboardInterrupt:
        pass
    finally:
        state.sio.disconnect()


if __name__ == "__main__":
    main()


