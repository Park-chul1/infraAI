"""Remember a verified checkpoint and its Python runtime for this local checkout."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "private" / "model.json"


def local_model():
    if not SETTINGS.is_file():
        return {}
    with SETTINGS.open(encoding="utf-8") as source:
        config = json.load(source)
    for key in ("checkpoint", "python"):
        if not isinstance(config.get(key), str) or not Path(config[key]).is_absolute():
            raise ValueError(f"Invalid local model setting: {key}")
    return config


def main():
    parser = argparse.ArgumentParser(description="Verify local weights and enable them for this checkout")
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--python", type=Path, default=Path(sys.executable),
                        help="Python in an environment with torch and Pillow")
    args = parser.parse_args()
    # Preserve the venv executable path. Resolving its symlink selects the system Python.
    executable = args.python.expanduser().absolute()
    checkpoint = args.checkpoint.expanduser().resolve(strict=True)
    if not checkpoint.is_file():
        parser.error("checkpoint must be a file")
    probe = ("from infraai.detector import load_detector; import sys; "
             "model = load_detector(sys.argv[1], 'cpu'); "
             "print(model.model_version, model.checkpoint_sha256, flush=True)")
    subprocess.run([str(executable), "-c", probe, str(checkpoint)], cwd=ROOT, check=True)
    config = {"checkpoint": str(checkpoint), "python": str(executable)}
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=SETTINGS.parent,
                                     delete=False) as output:
        json.dump(config, output, ensure_ascii=False, indent=2)
        output.write("\n")
        temporary = Path(output.name)
    try:
        os.replace(temporary, SETTINGS)
    finally:
        temporary.unlink(missing_ok=True)
    print("설정 완료. 이 저장소에서 python3 -m infraai 로 시작하세요.")


if __name__ == "__main__":
    main()
