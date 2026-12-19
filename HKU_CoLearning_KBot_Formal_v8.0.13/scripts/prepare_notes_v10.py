"""Verify local V10 model files. Fetch missing files only on explicit --download."""
import argparse
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
CHECKSUMS = {
    "config.json":"380e02c93f431831be65d99a4e7e5f67c133985bf2e77d9d4eba46847190bacc",
    "model.safetensors":"821d1aa69520101d6e0737f78a042ae25b19e5cb9160701909d10434f4aeb0ae",
    "special_tokens_map.json":"3c3507f36dff57bce437223db3b3081d1e2b52ec3e56ee55438193ecb2c94dd6",
    "tokenizer_config.json":"a5c2e5a7b1a29a0702cd28c08a399b5ecc110c263009d17f7e3b415f25905fd8",
    "tokenizer.json":"d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "vocab.txt":"07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
}


def verify(path, expected):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for part in iter(lambda: stream.read(1048576), b""):
            digest.update(part)
    if digest.hexdigest() != expected:
        raise ValueError("Unexpected model file digest: " + path.name)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--download", action="store_true")
    args.add_argument("--directory", type=Path, default=Path(__file__).resolve().parents[1]/"models"/MODEL.split("/")[-1])
    options = args.parse_args()
    for name, digest in CHECKSUMS.items():
        dest = options.directory/name
        if not dest.exists() and options.download:
            dest.parent.mkdir(exist_ok=True, parents=True)
            with NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                part = Path(tmp.name)
            try:
                with urlopen(f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}", timeout=90) as remote:
                    with part.open("wb") as output:
                        while block := remote.read(1048576):
                            output.write(block)
                            if output.tell() > 100_000_000:
                                raise ValueError("Unexpected size")
                verify(part, digest)
                if not dest.exists():
                    part.rename(dest)
            finally:
                part.unlink(missing_ok=True)
        verify(dest, digest)
        print("verified", name)


if __name__ == "__main__":
    main()
