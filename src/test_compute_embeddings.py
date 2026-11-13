"""Tests for compute_embeddings helpers.

Covers the GPU-memory → batch-size heuristic, and the input type that
encode_narratives hands the model (with SentenceTransformer mocked out).
"""

import pytest

from . import compute_embeddings

SERIES_FIX_NOT_YET = pytest.mark.xfail(
    strict=True, reason="encode_narratives still passes a Series")


_GB = 1024 ** 3


class TestRecommendBatchSizeFromGpuMemory:
    """Tier table for choosing a default batch_size from total GPU memory."""

    def test_tiny_gpu_falls_back_to_64(self):
        # 4 GB devices (e.g. older laptops) — keep the pre-existing default.
        assert compute_embeddings.recommend_batch_size_from_gpu_memory(4 * _GB) == 64

    def test_8_gb_class(self):
        assert compute_embeddings.recommend_batch_size_from_gpu_memory(8 * _GB) == 128
        assert compute_embeddings.recommend_batch_size_from_gpu_memory(10 * _GB) == 128

    def test_16_gb_class(self):
        assert compute_embeddings.recommend_batch_size_from_gpu_memory(16 * _GB) == 256

    def test_24_gb_class(self):
        # The "dev box" tier — 3090 / 4090 / A5000.
        assert compute_embeddings.recommend_batch_size_from_gpu_memory(24 * _GB) == 512

    def test_40_gb_class(self):
        # A100-40 / A6000.
        assert compute_embeddings.recommend_batch_size_from_gpu_memory(40 * _GB) == 1024

    def test_80_gb_class(self):
        # A100-80 / H100.
        assert compute_embeddings.recommend_batch_size_from_gpu_memory(80 * _GB) == 2048

    def test_monotonic_non_decreasing(self):
        """A larger GPU never picks a smaller batch size than a smaller one."""
        prev = 0
        for gb in (1, 4, 6, 8, 12, 16, 20, 24, 28, 40, 44, 64, 80, 128):
            val = compute_embeddings.recommend_batch_size_from_gpu_memory(gb * _GB)
            assert val >= prev, f"regression at {gb} GB: {val} < {prev}"
            prev = val

    def test_returns_power_of_two(self):
        """Result is always a power of two — keeps SBERT happy and pairs
        nicely with most GPU warp sizes."""
        for gb in (1, 6, 8, 12, 16, 20, 24, 28, 40, 44, 64, 80, 128):
            val = compute_embeddings.recommend_batch_size_from_gpu_memory(gb * _GB)
            assert val & (val - 1) == 0, f"{val} is not a power of two"


class TestEmbeddingsComputerBatchSizeParam:
    """The new constructor parameter must round-trip onto the instance."""

    def test_default_is_none(self):
        ec = compute_embeddings.EmbeddingsComputer(idir="/tmp")
        assert ec.batch_size is None

    def test_explicit_value_kept(self):
        ec = compute_embeddings.EmbeddingsComputer(idir="/tmp", batch_size=128)
        assert ec.batch_size == 128


@SERIES_FIX_NOT_YET
class TestEncodeNarrativesInput:
    """sentence-transformers 5.x rejects a pandas Series ("Unsupported
    input type: Series"); run() passes df.description.astype(str), so
    encode_narratives must hand the model a plain list of str."""

    def _encode(self, narratives, gpus=0):
        from unittest import mock
        import numpy
        model = mock.MagicMock()
        model.encode.side_effect = lambda n, **kw: numpy.zeros((len(n), 3))
        model.encode_multi_process.side_effect = (
            lambda n, pool, **kw: numpy.zeros((len(n), 3)))
        with mock.patch.object(compute_embeddings, 'SentenceTransformer',
                               return_value=model), \
                mock.patch.object(compute_embeddings.torch.cuda,
                                  'is_available', return_value=False), \
                mock.patch.object(compute_embeddings.torch.cuda,
                                  'device_count', return_value=gpus):
            ec = compute_embeddings.EmbeddingsComputer(idir="/tmp")
            out = ec.encode_narratives(narratives)
        return model, out

    def test_series_reaches_the_model_as_a_list(self):
        import pandas
        model, out = self._encode(pandas.Series(['a', 'b'], index=[7, 9]))
        sent = model.encode.call_args.args[0]
        assert type(sent) is list and sent == ['a', 'b']
        assert len(out) == 2

    def test_multi_gpu_path_gets_a_list_too(self):
        import pandas
        model, _ = self._encode(pandas.Series(['a', 'b']), gpus=2)
        sent = model.encode_multi_process.call_args.args[0]
        assert type(sent) is list and sent == ['a', 'b']
