"""Offline checks for the V10 model distributed with Git LFS."""
import hashlib
from io import BytesIO

import pytest

from scripts import prepare_notes_v10 as model


def test_distributed_files_match_pinned_revision():
    for name, digest in model.CHECKSUMS.items():
        path = model.DEFAULT_DIRECTORY / name
        if name == "model.safetensors" and model.is_pointer(path, digest):
            # CI may check out the repository with LFS downloads disabled.
            continue
        model.verify(path, digest)


@pytest.fixture
def weight(tmp_path, monkeypatch):
    path = tmp_path / "model.safetensors"
    digest = hashlib.sha256(b"weights").hexdigest()
    monkeypatch.setattr(model, "CHECKSUMS", {path.name: digest})
    monkeypatch.setattr(model, "urlopen", lambda *a, **kw: pytest.fail("Unexpected download"))
    path.write_bytes(f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize 7\n".encode())
    return path


def test_offline_preflight_rejects_pointers_and_missing_files(weight):
    with pytest.raises(ValueError, match="pointer.*git lfs pull"):
        model.prepare(weight.parent)
    weight.unlink()
    with pytest.raises(ValueError, match="missing.*git lfs pull"):
        model.prepare(weight.parent)


def test_explicit_download_replaces_pointer_only_after_verification(weight, monkeypatch):
    pointer = weight.read_bytes()
    monkeypatch.setattr(model, "urlopen", lambda *a, **kw: BytesIO(b"truncated"))
    with pytest.raises(ValueError, match="digest"):
        model.prepare(weight.parent, download=True)
    assert weight.read_bytes() == pointer
    assert list(weight.parent.iterdir()) == [weight]
    monkeypatch.setattr(model, "urlopen", lambda *a, **kw: BytesIO(b"weights"))
    model.prepare(weight.parent, download=True)
    assert weight.read_bytes() == b"weights"
    model.prepare(weight.parent)


def test_unexpected_local_weights_are_never_overwritten(weight):
    weight.write_bytes(b"local model")
    with pytest.raises(ValueError, match="digest"):
        model.prepare(weight.parent, download=True)
    assert weight.read_bytes() == b"local model"
