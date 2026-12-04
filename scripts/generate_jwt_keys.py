#!/usr/bin/env python3
"""Generate an asymmetric keypair for local JWT development.

Usage:
    python scripts/generate_jwt_keys.py            # EdDSA (Ed25519), recommended
    python scripts/generate_jwt_keys.py --alg RS256 --bits 3072
    python scripts/generate_jwt_keys.py --out-dir .secrets/jwt

The generated files are written with owner-only permissions.  Never commit
them; staging and production must provide keys through a secret manager.
"""

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.common.jwt_auth import (  # noqa: E402
    generate_ed25519_keypair,
    generate_rsa_keypair,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a JWT signing keypair.")
    parser.add_argument(
        "--alg",
        choices=["EdDSA", "RS256"],
        default="EdDSA",
        help="Key algorithm (default: EdDSA)",
    )
    parser.add_argument("--bits", type=int, default=2048, help="RSA key size (RS256 only)")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=PROJECT_ROOT / ".secrets" / "jwt",
        help="Directory for private.pem and public.pem",
    )
    args = parser.parse_args()

    if args.alg == "EdDSA":
        private_pem, public_pem = generate_ed25519_keypair()
    else:
        if args.bits < 2048:
            parser.error("RS256 keys must be at least 2048 bits")
        private_pem, public_pem = generate_rsa_keypair(bits=args.bits)

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    private_path = out_dir / "private.pem"
    public_path = out_dir / "public.pem"

    private_path.write_text(private_pem, encoding="ascii")
    public_path.write_text(public_pem, encoding="ascii")
    os.chmod(private_path, 0o600)
    os.chmod(public_path, 0o644)

    print(f"Wrote {args.alg} private key: {private_path}")
    print(f"Wrote {args.alg} public key:  {public_path}")
    print()
    print("Load them into the environment for local development:")
    print(f"export JWT_ALGORITHM={args.alg}")
    print(f'export JWT_PRIVATE_KEY="$(cat {private_path})"')
    print(f'export JWT_PUBLIC_KEY="$(cat {public_path})"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
