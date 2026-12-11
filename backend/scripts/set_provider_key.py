"""
Store a provider API key ENCRYPTED in the database.
Run from the backend folder:   python -m scripts.set_provider_key openai
                               python -m scripts.set_provider_key anthropic

The key is typed into a hidden prompt, so it never appears on screen,
in your PowerShell history, in a file, or in git.
"""
import asyncio
import getpass
import sys

from sqlalchemy import select, update

from app.core.crypto import encrypt_secret
from app.db.models import Provider, ProviderCredential
from app.db.session import SessionLocal, engine


async def store(provider_name: str) -> None:
    async with SessionLocal() as db:
        provider = await db.scalar(select(Provider).where(Provider.name == provider_name))
        if provider is None:
            raise SystemExit(
                f"Provider '{provider_name}' not in the database. "
                "Set enabled: true in config/providers.yaml and run: python -m scripts.sync_config"
            )

        key = getpass.getpass(f"Paste the {provider_name} API key (hidden) and press Enter: ").strip()
        if len(key) < 20:
            raise SystemExit("That doesn't look like a valid API key - nothing saved.")

        # Deactivate older keys (keeps them for audit, but they are no longer used)
        await db.execute(
            update(ProviderCredential)
            .where(ProviderCredential.provider_id == provider.id)
            .values(is_active=False)
        )
        db.add(
            ProviderCredential(
                provider_id=provider.id,
                encrypted_key=encrypt_secret(key),
                key_hint=f"...{key[-4:]}",
                is_active=True,
            )
        )
        await db.commit()
        print(f"Saved (encrypted). Key hint: ...{key[-4:]}")


async def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.set_provider_key <openai|anthropic>")
    try:
        await store(sys.argv[1])
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
