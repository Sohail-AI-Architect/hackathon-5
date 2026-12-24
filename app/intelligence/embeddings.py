"""
Embedding Service

Generates and manages vector embeddings for knowledge base articles.
Uses OpenAI's text-embedding-ada-002 (1536 dimensions).
"""

from typing import List

import numpy as np
from openai import AsyncOpenAI

from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class EmbeddingService:
    """
    Service for generating text embeddings using OpenAI.

    Handles:
    - Single and batch embedding generation
    - Embedding dimension validation
    - Retry logic for API failures
    """

    def __init__(self):
        # Use OpenRouter for embeddings (OpenAI-compatible API)
        self.client = AsyncOpenAI(
            api_key=settings.OPENROUTER_API_KEY,
            base_url=settings.OPENROUTER_BASE_URL
        )
        # Embedding model (e.g., 'text-embedding-3-small' or 'openai/text-embedding-ada-002')
        self.model = settings.EMBEDDING_MODEL
        # Most embedding models use 1536 dimensions (ada-002, text-embedding-3-small)
        self.dimensions = 1536
        self.max_batch_size = 50  # API limit

    async def generate_embedding(self, text: str) -> List[float]:
        """
        Generate embedding for a single text.

        Args:
            text: Input text to embed

        Returns:
            List of 1536 floats representing the embedding
        """
        try:
            response = await self.client.embeddings.create(
                model=self.model,
                input=text
            )
            embedding = response.data[0].embedding

            # Validate dimensions
            if len(embedding) != self.dimensions:
                logger.warning(
                    "Embedding dimension mismatch",
                    expected=self.dimensions,
                    actual=len(embedding)
                )
            return embedding
        except Exception as e:
            logger.error("Failed to generate embedding", error=str(e), exc_info=True)
            raise

    async def generate_embeddings_batch(
        self,
        texts: List[str]
    ) -> List[List[float]]:
        """
        Generate embeddings for multiple texts in batches.

        Args:
            texts: List of input texts

        Returns:
            List of embeddings (one per text)
        """
        if not texts:
            return []

        # Process in batches
        all_embeddings = []
        for i in range(0, len(texts), self.max_batch_size):
            batch = texts[i:i + self.max_batch_size]
            try:
                response = await self.client.embeddings.create(
                    model=self.model,
                    input=batch
                )
                # Sort by index to maintain order
                embeddings = sorted(response.data, key=lambda x: x.index)
                all_embeddings.extend([e.embedding for e in embeddings])
            except Exception as e:
                logger.error(
                    "Failed to generate batch embeddings",
                    batch_start=i,
                    batch_size=len(batch),
                    error=str(e)
                )
                raise

        return all_embeddings

    async def embed_knowledge_article(
        self,
        title: str,
        content: str,
        combine: bool = True
    ) -> List[float]:
        """
        Generate embedding for a knowledge base article.

        Args:
            title: Article title
            content: Article content
            combine: If True, combine title+content; if False, embed content only

        Returns:
            Embedding vector
        """
        text = f"{title}\n\n{content}" if combine else content
        # Truncate if needed (OpenAI has token limits)
        text = text[:8000]  # Conservative limit for ada-002
        return await self.generate_embedding(text)

    def cosine_similarity(
        self,
        a: List[float],
        b: List[float]
    ) -> float:
        """
        Calculate cosine similarity between two vectors.

        Args:
            a: First vector
            b: Second vector

        Returns:
            Cosine similarity score (-1 to 1, higher is more similar)
        """
        a_array = np.array(a)
        b_array = np.array(b)
        return float(np.dot(a_array, b_array) /
                    (np.linalg.norm(a_array) * np.linalg.norm(b_array)))

    async def search_similar(
        self,
        query: str,
        candidates: List[tuple[str, List[float]]],
        top_k: int = 5
    ) -> List[tuple[str, float, dict]]:
        """
        Find most similar items to a query string.

        Args:
            query: Search query
            candidates: List of (id, embedding) tuples
            top_k: Number of top results to return

        Returns:
            List of (id, score, metadata) sorted by similarity
        """
        query_embedding = await self.generate_embedding(query)

        # Calculate similarities
        scored = []
        for item_id, embedding in candidates:
            score = self.cosine_similarity(query_embedding, embedding)
            scored.append((item_id, score, {"embedding": embedding}))

        # Sort by score descending
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]


# Singleton instance
embedding_service = EmbeddingService()
