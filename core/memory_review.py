"""
core/memory_review.py
===============================================================================
Intelligence Layer (Phase 4): proactive memory management engine.

Runs periodic reviews to detect duplicates, conflicts, stale items, and patterns,
generating suggestions for the Suggestions inbox.
"""

from __future__ import annotations

import logging
import math
import re
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ─── Text similarity utilities (TF-IDF cosine, no external deps) ──────────

_STOP_WORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "do", "does", "did", "will", "would",
    "could", "should", "may", "might", "shall", "can", "i", "me", "my",
    "we", "our", "you", "your", "he", "she", "it", "they", "them", "this",
    "that", "these", "those", "am", "its", "not", "no", "nor", "so", "up",
    "out", "if", "about", "into", "over", "all", "also", "just", "very",
})


def _tokenize(text: str) -> list[str]:
    """Split text into lowercase tokens, filtering stop words and short words."""
    tokens = re.findall(r"[a-zA-Z]\w{2,}", text.lower())
    return [t for t in tokens if t not in _STOP_WORDS]


def _term_frequencies(tokens: list[str]) -> dict[str, float]:
    tf: dict[str, float] = {}
    for t in tokens:
        tf[t] = tf.get(t, 0) + 1
    total = len(tokens)
    if total:
        for k in tf:
            tf[k] /= total
    return tf


def cosine_similarity(text_a: str, text_b: str) -> float:
    """Compute cosine similarity between two texts using TF-IDF-like weighting."""
    tokens_a = _tokenize(text_a)
    tokens_b = _tokenize(text_b)
    if not tokens_a or not tokens_b:
        return 0.0

    tf_a = _term_frequencies(tokens_a)
    tf_b = _term_frequencies(tokens_b)
    all_terms = set(tf_a) | set(tf_b)
    if not all_terms:
        return 0.0

    idf: dict[str, float] = {}
    n = 2
    for term in all_terms:
        df = (1 if term in tf_a else 0) + (1 if term in tf_b else 0)
        idf[term] = math.log((n + 1) / (df + 1)) + 1

    dot = sum(tf_a.get(t, 0) * idf[t] * tf_b.get(t, 0) * idf[t] for t in all_terms)
    norm_a = math.sqrt(sum((tf_a.get(t, 0) * idf[t]) ** 2 for t in all_terms))
    norm_b = math.sqrt(sum((tf_b.get(t, 0) * idf[t]) ** 2 for t in all_terms))

    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


# ─── Review Engine ────────────────────────────────────────────────────────

class MemoryReviewEngine:
    """Orchestrates periodic memory review cycles.

    Scans the memory store for:
    - Duplicate items (high cosine similarity)
    - Conflicting facts (same category, different values)
    - Stale items (not accessed recently) → suggest archival
    - Low-confidence items → suggest review
    - Category imbalance → suggest reorg
    """

    def __init__(self, memory_v3: Any, notification_store: Any,
                 similarity_threshold: float = 0.65) -> None:
        self._memory = memory_v3
        self._notifications = notification_store
        self._threshold = similarity_threshold

    # ── Main entry point ────────────────────────────────────────────────

    def run_full_review(self) -> dict[str, Any]:
        """Run all review checks. Returns a report of what was found."""
        logger.info("Starting full memory review...")
        start = time.time()
        report: dict[str, Any] = {
            "duplicates": [],
            "conflicts": [],
            "stale_suggestions": 0,
            "low_confidence": 0,
            "patterns": 0,
        }

        report["duplicates"] = self._find_duplicates()
        report["conflicts"] = self._find_conflicts()
        report["stale_suggestions"] = self._suggest_archival()
        report["low_confidence"] = self._suggest_review_low_confidence()
        report["patterns"] = self._find_patterns()

        elapsed = time.time() - start
        report["elapsed_seconds"] = round(elapsed, 2)
        logger.info(
            "Review complete: %d duplicates, %d conflicts, "
            "%d stale, %d low-confidence, %d patterns (%.2fs)",
            len(report["duplicates"]), len(report["conflicts"]),
            report["stale_suggestions"], report["low_confidence"],
            report["patterns"], elapsed,
        )
        return report

    # ── 1. Duplicate detection ──────────────────────────────────────────

    def _find_duplicates(self) -> list[dict[str, Any]]:
        """Compare active items pairwise using cosine similarity.
        Groups similar items into merge suggestions."""
        items = self._memory.list_items(limit=500)
        if len(items) < 2:
            return []

        dupes: list[dict[str, Any]] = []
        seen: set[str] = set()

        for i in range(len(items)):
            if items[i].id in seen:
                continue
            for j in range(i + 1, len(items)):
                if items[j].id in seen:
                    continue
                sim = cosine_similarity(items[i].content, items[j].content)
                if sim >= self._threshold:
                    existing = (
                    self._memory.suggestion_exists_by_source("dedup", "item_a", items[i].id)
                    or self._memory.suggestion_exists_by_source("dedup", "item_a", items[j].id)
                )
                    if not existing:
                        self._memory.add_suggestion(
                            content=f"Merge: \"{items[i].content[:80]}\" and "
                                    f"\"{items[j].content[:80]}\"",
                            short_summary=f"Merge similar items ({sim:.0%} match)",
                            category=items[i].category,
                            reason=f"These two items are {sim:.0%} similar and may be duplicates.",
                            source_type="dedup",
                            source_detail={
                                "item_a": items[i].id,
                                "item_b": items[j].id,
                                "similarity": round(sim, 3),
                            },
                            confidence=min(sim, 0.95),
                        )
                    dupes.append({
                        "item_a": items[i].id,
                        "item_b": items[j].id,
                        "similarity": round(sim, 3),
                    })
                    seen.add(items[i].id)
                    seen.add(items[j].id)
                    break  # each item grouped once
        return dupes

    # ── 2. Conflict detection ───────────────────────────────────────────

    def _find_conflicts(self) -> list[dict[str, Any]]:
        """Detect conflicting facts: same category/subcategory,
        high similarity but different content (contradictory)."""
        items = self._memory.list_items(limit=500)
        if len(items) < 2:
            return []

        # Group by category
        by_cat: dict[str, list[Any]] = defaultdict(list)
        for item in items:
            by_cat[item.category].append(item)

        conflicts: list[dict[str, Any]] = []
        for cat, grouped in by_cat.items():
            if len(grouped) < 2:
                continue
            for i in range(len(grouped)):
                for j in range(i + 1, len(grouped)):
                    a, b = grouped[i], grouped[j]
                    sim = cosine_similarity(a.content, b.content)
                    # Conflict: high similarity but not duplicate (0.5-0.75 range)
                    if 0.45 < sim < self._threshold:
                        desc = (
                            f"Potential conflict in '{cat}': "
                            f"\"{a.content[:60]}...\" vs "
                            f"\"{b.content[:60]}...\""
                        )
                        existing_conflicts = self._memory.list_conflicts()
                        already = any(
                            c.item_a_id in (a.id, b.id) and c.item_b_id in (a.id, b.id)
                            for c in existing_conflicts
                        )
                        if not already:
                            self._memory.add_conflict(a.id, b.id, description=desc)
                        conflicts.append({
                            "item_a": a.id,
                            "item_b": b.id,
                            "category": cat,
                        })
        return conflicts

    # ── 3. Archival suggestions ─────────────────────────────────────────

    def _suggest_archival(self) -> int:
        """Suggest archiving items not accessed in 30+ days."""
        items = self._memory.list_items(limit=500)
        now = datetime.now(timezone.utc)
        count = 0

        for item in items:
            if item.is_archived or item.is_pinned:
                continue
            if not item.last_accessed_at:
                # Never accessed → check created_at
                try:
                    created = datetime.fromisoformat(item.created_at)
                except (ValueError, TypeError):
                    continue
                days_since = (now - created.replace(tzinfo=timezone.utc)).days
            else:
                try:
                    last = datetime.fromisoformat(item.last_accessed_at)
                except (ValueError, TypeError):
                    continue
                days_since = (now - last.replace(tzinfo=timezone.utc)).days

            if days_since >= 30:
                if not self._memory.suggestion_exists_by_source("reorg", "item_id", item.id):
                    self._memory.add_suggestion(
                        content=f"Archive: \"{item.content[:80]}\"",
                        short_summary="Item not accessed in 30+ days",
                        category=item.category,
                        reason=f"This item hasn't been accessed in {days_since} days. "
                               "Consider archiving it to keep your memory clean.",
                        source_type="reorg",
                        source_detail={
                            "item_id": item.id,
                            "days_since_access": days_since,
                        },
                        confidence=0.6,
                    )
                    count += 1
        return count

    # ── 4. Low-confidence review suggestions ────────────────────────────

    def _suggest_review_low_confidence(self) -> int:
        """Suggest reviewing items with confidence < 0.5."""
        items = self._memory.list_items(limit=500)
        count = 0
        for item in items:
            if item.is_archived or item.confidence >= 0.5:
                continue
            if not self._memory.suggestion_exists_by_source("observation", "item_id", item.id):
                self._memory.add_suggestion(
                    content=f"Review: \"{item.content[:80]}\"",
                    short_summary="Low confidence item needs review",
                    category=item.category,
                    reason=f"This item was saved with only {item.confidence:.0%} confidence. "
                           "Please verify the information is correct.",
                    source_type="observation",
                    source_detail={
                        "item_id": item.id,
                        "confidence": item.confidence,
                    },
                    confidence=0.5,
                )
                count += 1
        return count

    # ── 5. Pattern recognition ──────────────────────────────────────────

    def _find_patterns(self) -> int:
        """Detect patterns: frequently mentioned topics, category imbalance."""
        items = self._memory.list_items(limit=500)
        count = 0

        # Category imbalance: if one category has > 50% of items
        if items:
            cat_counts = Counter(item.category for item in items)
            total = len(items)
            for cat, cnt in cat_counts.most_common(1):
                if cnt > total * 0.5 and cnt > 5:
                    if not self._memory.suggestion_exists_by_source("reorg", "category", cat):
                        self._memory.add_suggestion(
                            content=f"Reorganize: {cat} has {cnt}/{total} items ({cnt * 100 // total}%)",
                            short_summary="Category imbalance detected",
                            category="custom",
                            reason=f"The '{cat}' category contains {cnt} of {total} items. "
                                   "Consider splitting into subcategories.",
                            source_type="reorg",
                            source_detail={"category": cat, "count": cnt, "total": total},
                            confidence=0.6,
                        )
                        count += 1

        # Frequent unlinked entities (from content mentions)
        # Scan for capitalized words that might be entities
        entity_mentions: Counter[str] = Counter()
        for item in items:
            # Find potential entity names (2+ consecutive capitalized words)
            for m in re.finditer(r"\b([A-Z][a-z]*(?:\s+[A-Z][a-z]*)+)", item.content):
                name = m.group(0).strip()
                if len(name) > 2 and name not in ("My", "I Am"):
                    entity_mentions[name] += 1

        # Check existing entity nodes
        existing_names = {e.name.lower() for e in self._memory.list_entity_nodes()}

        for name, freq in entity_mentions.most_common(10):
            if freq >= 3 and name.lower() not in existing_names:
                if not self._memory.suggestion_exists_by_source("pattern", "name", name):
                    self._memory.add_suggestion(
                        content=f"Save entity: \"{name}\" mentioned {freq} times",
                        short_summary=f"Frequent entity: {name}",
                        category="custom",
                        reason=f"'{name}' appears {freq} times across your memories. "
                               "Should I save it as an entity?",
                        source_type="pattern",
                        source_detail={"name": name, "frequency": freq},
                        confidence=min(0.5 + freq * 0.05, 0.85),
                    )
                    count += 1
        return count


# ─── Convenience entry point ──────────────────────────────────────────────

def run_memory_review(app_state: Any) -> dict[str, Any]:
    """Run a full memory review cycle. Takes an object with .memory_v3 and
    .notification_store attributes (or a module with those globals)."""
    engine = MemoryReviewEngine(
        memory_v3=app_state.memory_v3,
        notification_store=app_state.notification_store,
    )
    return engine.run_full_review()
