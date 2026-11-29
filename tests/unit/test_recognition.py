"""Unit tests for in-memory face recognition, gallery matching, and similarity margins."""

import numpy as np
import pytest

from dh360_hi.vision.embedder import (
    EmbeddingResult,
    compute_cosine_similarity,
    normalize_l2,
)
from dh360_hi.vision.recognition import (
    FaceRecognizer,
    GalleryEntry,
    InMemoryGallery,
    RecognitionConfig,
    RecognitionOutcome,
)


def _create_unit_vector(dim: int = 128, axis: int = 0) -> np.ndarray:
    """Create a unit basis vector with 1.0 along the specified axis."""
    vec = np.zeros(dim, dtype=np.float32)
    vec[axis] = 1.0
    return vec


def _create_synthetic_embedding(seed_val: float, dim: int = 128) -> np.ndarray:
    """Create a deterministic non-trivial unit embedding vector."""
    np.random.seed(int(abs(seed_val * 1000)))  # noqa: NPY002
    raw = np.random.randn(dim).astype(np.float32)  # noqa: NPY002
    return normalize_l2(raw)


def test_empty_gallery_returns_no_match() -> None:
    """Verify recognizer returns NO_MATCH when gallery contains no enrolled identities."""
    recognizer = FaceRecognizer(gallery=InMemoryGallery())
    query = _create_unit_vector(128, 0)
    result = recognizer.recognize(query)

    assert result.outcome == RecognitionOutcome.NO_MATCH
    assert result.top_match is None
    assert result.is_identified is False


def test_single_entry_successful_identification() -> None:
    """Verify query matching registered identity above threshold is IDENTIFIED."""
    emb_alice = _create_synthetic_embedding(1.0)
    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p001",
                display_name="Alice Smith",
                embeddings=[emb_alice],
                model_name="SFace",
                model_version="2021dec",
            )
        ]
    )
    recognizer = FaceRecognizer(
        gallery=gallery, config=RecognitionConfig(similarity_threshold=0.60)
    )

    # Query with identical vector (cosine similarity = 1.0)
    res = recognizer.recognize(emb_alice)

    assert res.outcome == RecognitionOutcome.IDENTIFIED
    assert res.is_identified is True
    assert res.person_id == "p001"
    assert res.display_name == "Alice Smith"
    assert res.confidence_score == pytest.approx(1.0, abs=1e-4)


def test_unregistered_person_below_threshold() -> None:
    """Verify query with similarity below threshold returns UNREGISTERED."""
    emb_registered = _create_unit_vector(128, 0)
    emb_unknown = _create_unit_vector(128, 1)  # Orthogonal vector (similarity = 0.0)

    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p001",
                display_name="Alice",
                embeddings=[emb_registered],
            )
        ]
    )
    recognizer = FaceRecognizer(
        gallery=gallery, config=RecognitionConfig(similarity_threshold=0.65)
    )

    res = recognizer.recognize(emb_unknown)

    assert res.outcome == RecognitionOutcome.UNREGISTERED
    assert res.is_identified is False
    assert res.top_match is not None
    assert res.top_match.similarity < 0.65


def test_ambiguous_top_matches_returns_uncertain() -> None:
    """Verify outcome is UNCERTAIN when top-1 and top-2 are too close (below margin)."""
    base = _create_unit_vector(128, 0)
    # Create two very similar embeddings
    emb_alice = normalize_l2(base + 0.01 * _create_unit_vector(128, 1))
    emb_bob = normalize_l2(base + 0.02 * _create_unit_vector(128, 1))

    gallery = InMemoryGallery(
        [
            GalleryEntry(person_id="p001", display_name="Alice", embeddings=[emb_alice]),
            GalleryEntry(person_id="p002", display_name="Bob", embeddings=[emb_bob]),
        ]
    )
    # Requires similarity >= 0.60 and margin >= 0.10
    recognizer = FaceRecognizer(
        gallery=gallery,
        config=RecognitionConfig(similarity_threshold=0.60, min_similarity_margin=0.10),
    )

    res = recognizer.recognize(base)

    assert res.outcome == RecognitionOutcome.UNCERTAIN
    assert res.is_identified is False
    assert res.top_match is not None
    assert res.second_match is not None
    assert res.similarity_margin < 0.10


def test_multiple_embeddings_per_person_aggregation() -> None:
    """Verify multi-embedding aggregation correctly evaluates similarity across varied poses."""
    e1 = _create_unit_vector(128, 0)
    e2 = _create_unit_vector(128, 1)

    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p001",
                display_name="MultiPose User",
                embeddings=[e1, e2],
            )
        ]
    )

    # Max aggregation (default): query matching e2 will score 1.0
    rec_max = FaceRecognizer(
        gallery=gallery,
        config=RecognitionConfig(aggregation_method="max", similarity_threshold=0.60),
    )
    res_max = rec_max.recognize(e2)
    assert res_max.outcome == RecognitionOutcome.IDENTIFIED
    assert res_max.confidence_score == pytest.approx(1.0, abs=1e-4)

    # Mean aggregation: query matching e2 will score (0 + 1) / 2 = 0.50
    rec_mean = FaceRecognizer(
        gallery=gallery,
        config=RecognitionConfig(aggregation_method="mean", similarity_threshold=0.60),
    )
    res_mean = rec_mean.recognize(e2)
    assert res_mean.outcome == RecognitionOutcome.UNREGISTERED  # 0.50 < 0.60


def test_model_version_mismatch_rejected() -> None:
    """Verify recognizer rejects gallery entries when model name/version mismatches query."""
    emb = _create_unit_vector(128, 0)
    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p001",
                display_name="Legacy Enrolled",
                embeddings=[emb],
                model_name="SFace",
                model_version="2020jun",  # Incompatible version
            )
        ]
    )

    recognizer = FaceRecognizer(
        gallery=gallery,
        model_name="SFace",
        model_version="2021dec",
        config=RecognitionConfig(require_model_match=True),
    )

    query_res = EmbeddingResult(
        embedding=emb,
        model_name="SFace",
        model_version="2021dec",
        dimension=128,
        is_normalized=True,
    )
    res = recognizer.recognize(query_res)

    assert res.outcome == RecognitionOutcome.NO_MATCH
    assert res.is_model_compatible is False
    assert "Model mismatch" in res.details


def test_invalid_query_embedding_handled_safely() -> None:
    """Verify empty or zero-norm embeddings return NO_MATCH safely."""
    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p001",
                display_name="Alice",
                embeddings=[_create_unit_vector(128, 0)],
            )
        ]
    )
    recognizer = FaceRecognizer(gallery=gallery)

    # Zero vector
    zeros = np.zeros(128, dtype=np.float32)
    res_zero = recognizer.recognize(zeros)
    assert res_zero.outcome == RecognitionOutcome.NO_MATCH

    # Empty vector
    empty = np.array([], dtype=np.float32)
    res_empty = recognizer.recognize(empty)
    assert res_empty.outcome == RecognitionOutcome.NO_MATCH


def test_recognizer_replace_gallery_updates_recognition() -> None:
    """Verify replace_gallery replaces the active gallery and affects subsequent queries."""
    emb_alice = _create_unit_vector(128, 0)
    emb_bob = _create_unit_vector(128, 1)

    initial_gallery = InMemoryGallery(
        [GalleryEntry(person_id="p001", display_name="Alice", embeddings=[emb_alice])]
    )
    recognizer = FaceRecognizer(gallery=initial_gallery)

    # Query with Bob against Alice-only gallery -> UNREGISTERED
    res1 = recognizer.recognize(emb_bob)
    assert res1.outcome == RecognitionOutcome.UNREGISTERED

    # Atomically replace gallery with Bob
    updated_gallery = InMemoryGallery(
        [GalleryEntry(person_id="p002", display_name="Bob", embeddings=[emb_bob])]
    )
    recognizer.replace_gallery(updated_gallery)

    # Query with Bob now succeeds
    res2 = recognizer.recognize(emb_bob)
    assert res2.outcome == RecognitionOutcome.IDENTIFIED
    assert res2.person_id == "p002"
    assert res2.display_name == "Bob"

    # Query with Alice is now UNREGISTERED
    res3 = recognizer.recognize(emb_alice)
    assert res3.outcome == RecognitionOutcome.UNREGISTERED


def test_scalar_vs_vectorized_similarity_equivalence() -> None:
    """Verify vectorized matching is numerically equivalent to scalar cosine similarities."""
    np.random.seed(101)
    dim = 128
    entries = []
    for i in range(5):
        embs = [_create_synthetic_embedding(i * 10 + j, dim=dim) for j in range(3)]
        entries.append(
            GalleryEntry(
                person_id=f"p{i:03d}",
                display_name=f"Person {i}",
                embeddings=embs,
            )
        )

    gallery = InMemoryGallery(entries)
    recognizer = FaceRecognizer(gallery=gallery)

    query = _create_synthetic_embedding(999, dim=dim)
    res = recognizer.recognize(query)

    # Compute expected similarities with scalar compute_cosine_similarity
    expected_person_max = {}
    for entry in entries:
        expected_sims = [compute_cosine_similarity(query, e) for e in entry.embeddings]
        expected_person_max[entry.person_id] = max(expected_sims)

    # Top match must match the highest scalar person
    best_scalar_person = max(expected_person_max.items(), key=lambda kv: kv[1])[0]
    assert res.top_match is not None
    assert res.top_match.person_id == best_scalar_person
    assert res.top_match.similarity == pytest.approx(
        expected_person_max[best_scalar_person], abs=1e-5
    )

    # Every person similarity computed by _compute_person_similarity must match scalar exactly
    for entry in entries:
        vec_sim = recognizer._compute_person_similarity(query, entry)
        assert vec_sim == pytest.approx(expected_person_max[entry.person_id], abs=1e-5)


def test_random_normalized_embeddings_matching() -> None:
    """Verify matching across random normalized Gaussian embeddings preserves decision."""
    np.random.seed(202)
    dim = 128
    entries = []
    for i in range(10):
        embs = [_create_synthetic_embedding(float(i + 1), dim=dim)]
        entries.append(
            GalleryEntry(
                person_id=f"id_{i}",
                display_name=f"Random Person {i}",
                embeddings=embs,
            )
        )

    gallery = InMemoryGallery(entries)
    recognizer = FaceRecognizer(gallery=gallery)

    # Query matching person 4 exactly
    target_emb = entries[4].embeddings[0]
    res = recognizer.recognize(target_emb)

    assert res.outcome == RecognitionOutcome.IDENTIFIED
    assert res.person_id == "id_4"
    assert res.confidence_score == pytest.approx(1.0, abs=1e-5)


def test_non_normalized_embeddings_handling() -> None:
    """Verify gallery with unnormalized vectors produces accurate normalized cosine similarities."""
    dim = 128
    base_v = _create_unit_vector(dim, 0)
    unnorm_v1 = 4.5 * base_v
    unnorm_v2 = 0.2 * base_v

    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p_scale",
                display_name="Scaled Identity",
                embeddings=[unnorm_v1, unnorm_v2],
            )
        ]
    )
    recognizer = FaceRecognizer(gallery=gallery)
    res = recognizer.recognize(base_v)

    assert res.outcome == RecognitionOutcome.IDENTIFIED
    assert res.person_id == "p_scale"
    assert res.confidence_score == pytest.approx(1.0, abs=1e-5)


def test_zero_vector_in_gallery_handled_safely() -> None:
    """Verify zero vectors in gallery evaluate to 0.0 similarity without NaN or crash."""
    dim = 128
    zero_vec = np.zeros(dim, dtype=np.float32)
    valid_vec = _create_unit_vector(dim, 0)

    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p_zero",
                display_name="Zero Person",
                embeddings=[zero_vec],
            ),
            GalleryEntry(
                person_id="p_valid",
                display_name="Valid Person",
                embeddings=[valid_vec],
            ),
        ]
    )
    recognizer = FaceRecognizer(gallery=gallery)
    res = recognizer.recognize(valid_vec)

    assert res.outcome == RecognitionOutcome.IDENTIFIED
    assert res.person_id == "p_valid"
    assert res.second_match is not None
    assert res.second_match.person_id == "p_zero"
    assert res.second_match.similarity == pytest.approx(0.0, abs=1e-5)


def test_empty_gallery_and_zero_embedding_entries() -> None:
    """Verify entries with empty embeddings return -1.0 similarity and UNREGISTERED outcome."""
    dim = 128
    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p_empty",
                display_name="Empty Person",
                embeddings=[],
            )
        ]
    )
    recognizer = FaceRecognizer(gallery=gallery)
    query = _create_unit_vector(dim, 0)
    res = recognizer.recognize(query)

    assert res.outcome == RecognitionOutcome.UNREGISTERED
    assert res.top_match is not None
    assert res.top_match.person_id == "p_empty"
    assert res.top_match.similarity == -1.0


def test_multiple_identities_ranking_and_margins() -> None:
    """Verify ranking and margins across multiple competing identities."""
    dim = 128
    base = _create_unit_vector(dim, 0)
    # Target: highly similar (1.00)
    e_top = base
    # Competitor: moderately similar (0.80)
    e_second = normalize_l2(0.80 * base + 0.60 * _create_unit_vector(dim, 1))
    # Distant competitor (0.0)
    e_distant = _create_unit_vector(dim, 2)

    gallery = InMemoryGallery(
        [
            GalleryEntry(person_id="p_top", display_name="Top", embeddings=[e_top]),
            GalleryEntry(person_id="p_sec", display_name="Second", embeddings=[e_second]),
            GalleryEntry(person_id="p_dist", display_name="Distant", embeddings=[e_distant]),
        ]
    )
    recognizer = FaceRecognizer(
        gallery=gallery,
        config=RecognitionConfig(similarity_threshold=0.65, min_similarity_margin=0.08),
    )
    res = recognizer.recognize(base)

    assert res.outcome == RecognitionOutcome.IDENTIFIED
    assert res.person_id == "p_top"
    assert res.top_match.similarity > res.second_match.similarity
    assert res.similarity_margin == pytest.approx(0.20, abs=1e-5)


def test_equal_similarity_scores_stable_tie_breaking() -> None:
    """Verify stable tie-breaking when two identities achieve identical similarity scores."""
    dim = 128
    same_emb = _create_unit_vector(dim, 0)

    # p_first registered before p_second
    gallery = InMemoryGallery(
        [
            GalleryEntry(person_id="p_first", display_name="First", embeddings=[same_emb]),
            GalleryEntry(person_id="p_second", display_name="Second", embeddings=[same_emb]),
        ]
    )
    recognizer = FaceRecognizer(gallery=gallery)
    res = recognizer.recognize(same_emb)

    # Stable sort must select p_first as top_match
    assert res.top_match is not None
    assert res.top_match.person_id == "p_first"
    assert res.second_match is not None
    assert res.second_match.person_id == "p_second"
    assert res.top_match.similarity == pytest.approx(res.second_match.similarity, abs=1e-5)


def test_similarity_threshold_boundary_cases() -> None:
    """Verify exact boundary behavior immediately above and below authorization threshold."""
    dim = 128
    threshold = 0.65

    # Vector 1: similarity = 0.651 (> threshold)
    # Cos(theta) = 0.651 -> x = 0.651, y = sqrt(1 - 0.651^2)
    x_above = 0.651
    y_above = float(np.sqrt(1.0 - x_above**2))
    emb_above = np.zeros(dim, dtype=np.float32)
    emb_above[0] = x_above
    emb_above[1] = y_above

    # Vector 2: similarity = 0.649 (< threshold)
    x_below = 0.649
    y_below = float(np.sqrt(1.0 - x_below**2))
    emb_below = np.zeros(dim, dtype=np.float32)
    emb_below[0] = x_below
    emb_below[1] = y_below

    base = _create_unit_vector(dim, 0)

    # Test Above
    rec_above = FaceRecognizer(
        gallery=InMemoryGallery(
            [GalleryEntry(person_id="p_above", display_name="Above", embeddings=[emb_above])]
        ),
        config=RecognitionConfig(similarity_threshold=threshold),
    )
    res_above = rec_above.recognize(base)
    assert res_above.outcome == RecognitionOutcome.IDENTIFIED
    assert res_above.confidence_score > threshold

    # Test Below
    rec_below = FaceRecognizer(
        gallery=InMemoryGallery(
            [GalleryEntry(person_id="p_below", display_name="Below", embeddings=[emb_below])]
        ),
        config=RecognitionConfig(similarity_threshold=threshold),
    )
    res_below = rec_below.recognize(base)
    assert res_below.outcome == RecognitionOutcome.UNREGISTERED
    assert res_below.confidence_score < threshold


def test_invalid_embedding_dimensions_raises_value_error() -> None:
    """Verify gallery containing embedding of mismatched dimension raises ValueError."""
    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p_bad_dim",
                display_name="Bad Dimension Person",
                embeddings=[np.ones(64, dtype=np.float32)],  # 64-dim vs 128-dim query
            )
        ]
    )
    recognizer = FaceRecognizer(gallery=gallery)
    query_128 = _create_unit_vector(128, 0)

    with pytest.raises(
        ValueError, match="Embedding dimension 64 does not match query dimension 128"
    ):
        recognizer.recognize(query_128)


def test_mean_aggregation_scalar_equivalence() -> None:
    """Verify mean aggregation method produces identical results to scalar mean."""
    dim = 128
    e1 = _create_unit_vector(dim, 0)
    e2 = _create_unit_vector(dim, 1)

    gallery = InMemoryGallery(
        [
            GalleryEntry(
                person_id="p_mean",
                display_name="Mean Aggregation User",
                embeddings=[e1, e2],
            )
        ]
    )
    recognizer = FaceRecognizer(
        gallery=gallery,
        config=RecognitionConfig(aggregation_method="mean", similarity_threshold=0.40),
    )
    query = e1
    res = recognizer.recognize(query)

    # e1 dot e1 = 1.0, e2 dot e1 = 0.0 -> mean = 0.50
    assert res.outcome == RecognitionOutcome.IDENTIFIED
    assert res.confidence_score == pytest.approx(0.50, abs=1e-5)
