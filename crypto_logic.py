"""
Cryptographic primitives for a trustless two-player mental poker protocol.

We implement a simple commutative encryption scheme using modular exponentiation
over a large shared prime p, following the classic "Mental Poker" approach:

- Encryption: c = m^e mod p
- Decryption: m = c^(e^{-1} mod (p-1)) mod p

Where e is chosen such that gcd(e, p-1) = 1. This scheme is commutative:
(m^a)^b mod p == (m^b)^a mod p, enabling collaborative shuffling and layered
encryption/decryption without revealing plaintext cards prematurely.
"""

from __future__ import annotations

import secrets
import math


# 2048-bit MODP Group prime (RFC 3526 group 14). Represented as an integer.
# In a real deployment, both players must agree on this exact prime p in advance.
_P_HEX = (
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
    "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
    "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3D"
    "C2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D"
    "670C354E4ABC9804F1746C08CA237327FFFFFFFFFFFFFFFF"
)


def get_shared_prime() -> int:
    """Return the shared large prime p used for modular arithmetic."""
    return int(_P_HEX, 16)


def _random_coprime(modulus_minus_one: int) -> int:
    """Draw a random integer in [2, modulus_minus_one-1] coprime to modulus_minus_one."""
    while True:
        candidate = secrets.randbelow(modulus_minus_one - 2) + 2
        if math.gcd(candidate, modulus_minus_one) == 1:
            return candidate


def generate_keys(p: int) -> tuple[int, int]:
    """Generate a (public_exponent, private_exponent) pair for the shared prime p.

    - public_exponent is used for encrypt()
    - private_exponent is used for decrypt()
    """
    phi = p - 1
    public_exponent = _random_coprime(phi)
    # Python 3.8+: pow(e, -1, phi) computes modular inverse
    private_exponent = pow(public_exponent, -1, phi)
    return public_exponent, private_exponent


def encrypt(value: int, key: int, p: int) -> int:
    """Encrypt integer value with public exponent 'key' under modulus p."""
    if not (1 <= value < p):
        raise ValueError("value must be in [1, p-1]")
    return pow(value, key, p)


def decrypt(value: int, key: int, p: int) -> int:
    """Decrypt integer value with private exponent 'key' under modulus p."""
    if not (0 < value < p):
        raise ValueError("value must be in (0, p)")
    return pow(value, key, p)


def generate_blinding_factor(p: int) -> tuple[int, int]:
    """Generate a blinding factor r and its inverse r_inv modulo (p-1)."""
    phi = p - 1
    r = _random_coprime(phi)
    r_inv = pow(r, -1, phi)
    return r, r_inv


def apply_blind(ciphertext: int, r: int, p: int) -> int:
    """Apply multiplicative blinding exponent r: x = ciphertext^r mod p."""
    return pow(ciphertext, r, p)


def remove_blind(value: int, r_inv: int, p: int) -> int:
    """Remove blinding by exponentiating with r_inv: m = value^(r_inv) mod p."""
    return pow(value, r_inv, p)


