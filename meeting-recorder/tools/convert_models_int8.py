"""빌드용: whisper small·large-v3-turbo 원본을 CTranslate2 int8 저장본으로 변환합니다.

원본: openai/whisper-small, openai/whisper-large-v3-turbo(모두 MIT, 커밋 고정, 파일 해시 확인).
변환 도구는 requirements-convert.txt 에 판을 고정했고, 이 조합으로 변환하면 model.bin 이 늘 같은 바이트가 됩니다
(리눅스에서 두 번 변환해 같은 해시 확인). 결과 해시는 mrec/models.py 의 FILES 와 맞아야 합니다(다르면 실패).

사용(변환용 가상환경에서): python tools/convert_models_int8.py [models 폴더]
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from download_models import fetch, sha256  # noqa: E402
from mrec import models  # noqa: E402

SPECS = (
    ("small-int8", models.WHISPER_SMALL_DIR, models.OPENAI_SMALL, models.OPENAI_SMALL_FILES),
    ("turbo-int8", models.WHISPER_TURBO_DIR, models.OPENAI_TURBO, models.OPENAI_TURBO_FILES),
)


def convert_one(models_root: Path, tag: str, out_dir_name: str, base_url: str, src_files: dict[str, str]) -> int:
    out = models_root / out_dir_name
    targets = [f for f in models.FILES if f.convert == tag]
    if all((models_root / f.rel).is_file() and sha256(models_root / f.rel) == f.sha256 for f in targets):
        print(f"있음: {tag}(해시 일치)")
        return 0
    src = Path(tempfile.mkdtemp(prefix=f"{tag}_src_"))
    try:
        for name, digest in src_files.items():
            print(f"[{tag}] 받는 중: {name}", flush=True)
            fetch(f"{base_url}/{name}", src / name)
            if digest and sha256(src / name) != digest:
                print(f"[{tag}] 원본 해시 불일치: {name}")
                return 1
        from ctranslate2.converters import TransformersConverter

        tmp_out = Path(tempfile.mkdtemp(prefix=f"{tag}_out_")) / "out"
        try:
            TransformersConverter(str(src), copy_files=["tokenizer.json", "preprocessor_config.json"]).convert(
                str(tmp_out), quantization="int8", force=True)
            bad = []
            for f in targets:
                p = tmp_out / Path(f.rel).name
                if not p.is_file() or sha256(p) != f.sha256:
                    bad.append(Path(f.rel).name)
            if bad:
                print(f"[{tag}] 변환 결과 해시가 고정값과 다름:", bad)
                return 1
            out.mkdir(parents=True, exist_ok=True)
            for f in targets:
                shutil.copyfile(tmp_out / Path(f.rel).name, models_root / f.rel)
            print(f"완료: {out}")
            return 0
        finally:
            shutil.rmtree(tmp_out.parent, ignore_errors=True)
    finally:
        shutil.rmtree(src, ignore_errors=True)


def main(models_root: Path) -> int:
    for tag, out_dir_name, base_url, src_files in SPECS:
        rc = convert_one(models_root, tag, out_dir_name, base_url, src_files)
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "models"))
