## PeerPoker: Trustless Two-Player Texas Hold'em (Mental Poker skeleton)

This is a minimal, runnable skeleton demonstrating a two-player, trustless shuffle and deal based on commutative modular exponentiation from the 1979 "Mental Poker" paper (Shamir, Rivest, Adleman).

### Features
- Commutative encryption with a shared large prime: `c = m^e mod p`, decryption via modular inverse of `e` modulo `p-1`.
- Collaborative shuffle: host encrypts and sends deck → client shuffles and re-encrypts → host removes its layer.
- Trustless reveal using blinded decryption for host cards and community cards.
- Networking via Flask-SocketIO (host) and python-socketio (client).

### Project Files
- `crypto_logic.py`: Key generation, encrypt/decrypt, blinding utilities.
- `game_logic.py`: Card mapping, deck generation and dealing.
- `host.py`: Flask-SocketIO server; orchestrates protocol and community reveals.
- `client.py`: Connects to host; shuffles, encrypts, and serves blinded decrypts; shows client hole cards.
- `requirements.txt`: Python dependencies.

### Setup
1. Create a virtual environment (Windows PowerShell):
   ```powershell
   cd PeerPoker
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Start the host (server):
   ```powershell
   python host.py
   ```

3. Start the client (in a second terminal):
   ```powershell
   python client.py
   ```
   When prompted, enter the host address, e.g. `127.0.0.1:5000` for local testing or your LAN IP like `192.168.1.20:5000`.

### Flow Summary
1. Host generates ordered deck 1..52, encrypts with host public key, sends to client with `p`.
2. Client generates its keys, shuffles the deck, encrypts each card with client key, returns the deck.
3. Host removes its own layer, leaving deck encrypted only with client key, deals 2-2-3-1-1 from the top.
4. Host learns its cards and community using blinded requests to the client (client returns `m^r`, host removes blind).
5. Client directly decrypts and displays its own hole cards locally.

### Notes
- This is a demo skeleton, not a production system. It omits authentication, persistence, reconnection, and robust error handling.
- The prime `p` is a standard 2048-bit MODP prime (RFC 3526 group 14).


