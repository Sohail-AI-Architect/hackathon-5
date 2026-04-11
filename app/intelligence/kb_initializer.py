"""
Knowledge Base Initializer

Utilities for populating the knowledge base with embeddings.
Run this script to seed the knowledge base with articles.
"""

import asyncio
from typing import List
from app.core.database import get_db
from app.models import KnowledgeBase
from app.intelligence.embeddings import embedding_service
from app.crud.base import CRUDBase

crud_kb = CRUDBase(KnowledgeBase)


# Sample knowledge base articles
SAMPLE_ARTICLES = [
    {
        "title": "How to Reset Your Password",
        "content": """
        To reset your password:

        1. Go to the login page
        2. Click "Forgot Password"
        3. Enter your email address
        4. Check your inbox for a reset link
        5. Click the link and set a new password
        6. Log in with your new password

        Note: The reset link expires in 24 hours for security.
        If you don't receive an email, check your spam folder.
        """,
        "category": "account",
        "tags": ["password", "security", "login", "account"]
    },
    {
        "title": "Configuring Two-Factor Authentication (2FA)",
        "content": """
        Enable 2FA for enhanced security:

        1. Navigate to Settings → Security
        2. Click "Enable Two-Factor Authentication"
        3. Scan the QR code with your authenticator app (Google Authenticator, Authy, etc.)
        4. Enter the 6-digit code from your app
        5. Save your backup codes in a secure location

        Once enabled, you'll need your phone (or backup codes) when logging in.
        """,
        "category": "security",
        "tags": ["2fa", "security", "authentication", "mfa"]
    },
    {
        "title": "Upgrading Your Subscription Plan",
        "content": """
        To upgrade your subscription:

        1. Log in to your account
        2. Go to Billing → Subscription
        3. Click "Change Plan"
        4. Select the new plan you want
        5. Review the changes and confirm

        Your billing will be prorated. You'll be charged immediately
        for the difference, and your next billing date will adjust.

        Need help? Contact support for assistance with enterprise plans.
        """,
        "category": "billing",
        "tags": ["subscription", "billing", "upgrade", "pricing"]
    },
    {
        "title": "API Rate Limits and Best Practices",
        "content": """
        API Rate Limits:
        - Free tier: 100 requests/minute
        - Pro tier: 1000 requests/minute
        - Enterprise: Custom limits, contact sales

        Best Practices:
        1. Implement exponential backoff on 429 responses
        2. Use API keys securely (never expose in client code)
        3. Cache responses to reduce API calls
        4. Batch operations when possible
        5. Monitor your usage in the dashboard

        Exceeding limits will result in temporary blocks.
        """,
        "category": "api",
        "tags": ["api", "rate-limit", "integration", "developer"]
    },
    {
        "title": "Troubleshooting Integration Issues",
        "content": """
        Common integration issues and solutions:

        1. Invalid API Key
           - Verify you're using the correct key
           - Check that the key hasn't expired
           - Ensure proper permissions

        2. Connection Timeouts
           - Check your network connectivity
           - Verify firewall/proxy settings
           - Increase timeout thresholds

        3. Schema Validation Errors
           - Validate your payload against our schema
           - Check required fields and data types
           - Ensure proper JSON formatting

        4. Webhook Delivery Failures
           - Verify endpoint is publicly accessible
           - Check response codes (must be 2xx)
           - Ensure endpoint handles retries

        Still stuck? Create a support ticket with request IDs and error details.
        """,
        "category": "support",
        "tags": ["troubleshooting", "integration", "errors", "debugging"]
    },
]


async def generate_embedding_for_article(article: dict) -> List[float]:
    """Generate embedding for an article."""
    return await embedding_service.embed_knowledge_article(
        title=article["title"],
        content=article["content"]
    )


async def seed_knowledge_base(db, articles: List[dict]) -> None:
    """
    Seed the knowledge base with articles and their embeddings.

    Args:
        db: Async database session
        articles: List of article dictionaries with title, content, category, tags
    """
    logger.info("Starting knowledge base seeding", article_count=len(articles))

    # Generate embeddings for all articles
    texts = [f"{a['title']}\n\n{a['content']}" for a in articles]
    embeddings = await embedding_service.generate_embeddings_batch(texts)

    # Create records
    for idx, article in enumerate(articles):
        kb_entry = KnowledgeBase(
            title=article["title"],
            content=article["content"],
            embedding=embeddings[idx],
            category=article["category"],
            tags=article["tags"],
            source_url=None,
            is_active=True,
            version=1
        )
        db.add(kb_entry)
        logger.debug("Added knowledge article", title=article["title"][:50])

    await db.commit()
    logger.info("Knowledge base seeding complete", count=len(articles))


async def list_knowledge_base() -> List[KnowledgeBase]:
    """List all knowledge base entries."""
    async for db in get_db():
        result = await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.is_active == True)
        )
        return result.scalars().all()


async def main():
    """Entrypoint for seeding knowledge base."""
    import sys
    logging.basicConfig(level=logging.INFO)

    async for db in get_db():
        try:
            # Check existing count
            from sqlalchemy import func
            result = await db.execute(
                select(func.count()).select_from(KnowledgeBase)
            )
            count = result.scalar_one()

            if count > 0:
                print(f"Knowledge base already has {count} articles. Skipping.")
                sys.exit(0)

            # Seed articles
            await seed_knowledge_base(db, SAMPLE_ARTICLES)
            print(f"Successfully seeded {len(SAMPLE_ARTICLES)} articles.")

            # List them
            articles = await list_knowledge_base()
            for art in articles:
                print(f"- {art.title} ({art.category})")

        except Exception as e:
            print(f"Error seeding knowledge base: {e}")
            sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
