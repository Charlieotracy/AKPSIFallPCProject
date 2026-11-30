"""Create a bearer API token for a user (CUJ: hosted or token-authenticated backend).

Run from backend/ after `uv run alembic upgrade head`:
    uv run python scripts/create_token.py --user alice --label "alice laptop"
The token is printed once to stdout and only its SHA-256 hash is stored. Paste it into the
side panel's Settings > Backend connection. `--revoke` revokes every token for the user.
"""

from __future__ import annotations

import argparse
import asyncio

from app.config import Settings
from app.db.session import make_engine, make_sessionmaker
from app.services.auth import create_api_token, revoke_api_tokens


async def _main(args: argparse.Namespace) -> None:
    engine = make_engine(Settings().resolved_database_url)
    try:
        async with make_sessionmaker(engine)() as session, session.begin():
            if args.revoke:
                count = await revoke_api_tokens(session, user_id=args.user)
                print(f"revoked {count} token(s) for {args.user}")
                return
            token = await create_api_token(session, user_id=args.user, label=args.label)
        print(token)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--user", required=True)
    parser.add_argument("--label", default="side panel")
    parser.add_argument("--revoke", action="store_true")
    asyncio.run(_main(parser.parse_args()))
