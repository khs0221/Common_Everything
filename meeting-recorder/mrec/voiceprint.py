"""화자 성문(Voiceprint) 저장소, 오염 방지 학습, 화자 클러스터 매칭.

- 짧은 발화(< 3.0초)와 기존 대표 벡터에서 크게 벗어난 이상치(< 0.45)를 걸러
  겹말·오분류로 인한 프로필 오염을 막습니다.
- 참석자 명단(attendee_names)에 있는 프로필에는 소폭 가산점(+0.05)을 부여해
  탐욕적 1대1 매칭 정확도를 높입니다.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import diarize
from .audio_io import read_segment

MIN_ENROLL_SEC = 3.0
OUTLIER_SIM_THRESHOLD = 0.45
MATCH_THRESHOLD = 0.58
ATTENDEE_BONUS = 0.05
MAX_WEIGHT_SAMPLES = 50


def default_data_dir() -> Path:
    """성문 및 연동 로그 기본 저장 폴더."""
    env = os.environ.get("MREC_DATA_DIR")
    if env:
        return Path(env)
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "MeetingRecorder"
    return Path.home() / ".local" / "share" / "MeetingRecorder"


def voiceprints_path(data_dir: Path | None = None) -> Path:
    """voiceprints.json 파일 경로."""
    base = Path(data_dir) if data_dir is not None else default_data_dir()
    return base / "voiceprints.json"


def _l2_normalize(vec: np.ndarray) -> np.ndarray | None:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    if arr.size == 0 or not np.all(np.isfinite(arr)):
        return None
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-12 or not np.isfinite(norm):
        return None
    return (arr / norm).astype(np.float32)


def _cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    va = np.asarray(a, dtype=np.float32).reshape(-1)
    vb = np.asarray(b, dtype=np.float32).reshape(-1)
    if va.size == 0 or va.shape != vb.shape:
        return 0.0
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class VoiceprintStore:
    """로컬 JSON 기반 화자 성문 저장소."""

    def __init__(self, path: Path | str | None = None, data_dir: Path | None = None):
        self.path = Path(path) if path is not None else voiceprints_path(data_dir)
        self._profiles: dict[str, dict] = {}
        self.load()

    def load(self) -> None:
        """디스크에서 성문 JSON 을 불러옵니다."""
        self._profiles = {}
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        profiles = raw.get("profiles", raw)
        if not isinstance(profiles, dict):
            return
        for name, entry in profiles.items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                continue
            centroid_raw = entry.get("centroid")
            if not isinstance(centroid_raw, list):
                continue
            centroid = _l2_normalize(np.asarray(centroid_raw, dtype=np.float32))
            if centroid is None:
                continue
            self._profiles[name] = {
                "centroid": centroid,
                "sample_count": max(1, int(entry.get("sample_count", 1))),
                "total_sec": max(0.0, float(entry.get("total_sec", 0.0))),
                "updated_at": str(entry.get("updated_at", "")),
            }

    def save(self) -> None:
        """임시 파일에 쓴 뒤 원자적으로 교체해 JSON 을 저장합니다."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "profiles": {
                name: {
                    "centroid": [float(x) for x in prof["centroid"].tolist()],
                    "sample_count": int(prof["sample_count"]),
                    "total_sec": round(float(prof["total_sec"]), 3),
                    "updated_at": str(prof["updated_at"]),
                }
                for name, prof in sorted(self._profiles.items())
            },
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def list_profiles(self) -> list[dict]:
        """등록된 화자 프로필 요약 목록을 반환합니다."""
        return [
            {
                "name": name,
                "sample_count": int(prof["sample_count"]),
                "total_sec": float(prof["total_sec"]),
                "updated_at": str(prof["updated_at"]),
            }
            for name, prof in sorted(self._profiles.items())
        ]

    def has_profile(self, name: str) -> bool:
        return name.strip() in self._profiles

    def delete_profile(self, name: str) -> bool:
        """지정한 이름의 프로필을 삭제합니다."""
        if name in self._profiles:
            del self._profiles[name]
            return True
        return False

    def clear(self) -> None:
        """모든 프로필을 비웁니다."""
        self._profiles.clear()

    def find_matching_profile(
        self,
        raw_vec: np.ndarray,
        threshold: float = MATCH_THRESHOLD,
    ) -> tuple[str, float] | None:
        """단일 임베딩과 가장 유사한 기존 프로필 (이름, 코사인 유사도)을 찾습니다."""
        vec = _l2_normalize(raw_vec)
        if vec is None or not self._profiles:
            return None
        best_name: str | None = None
        best_sim = -1.0
        for prof_name, prof in self._profiles.items():
            p_vec = prof["centroid"]
            if p_vec.shape != vec.shape:
                continue
            sim = _cosine_sim(vec, p_vec)
            if sim > best_sim:
                best_sim = sim
                best_name = prof_name
        if best_name is not None and best_sim >= threshold:
            return best_name, float(best_sim)
        return None

    def enroll_vectors(
        self,
        name: str,
        vectors: list[tuple[np.ndarray, float]],
    ) -> dict:
        """화자 임베딩 벡터 목록을 오염 방지 검사를 거쳐 학습합니다."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("화자 이름이 비어 있습니다")

        accepted = 0
        rejected = 0
        for raw_vec, duration_sec in vectors:
            dur = float(duration_sec)
            if dur < MIN_ENROLL_SEC:
                rejected += 1
                continue
            vec = _l2_normalize(raw_vec)
            if vec is None:
                rejected += 1
                continue

            existing = self._profiles.get(clean_name)
            if existing is not None:
                cur_centroid = existing["centroid"]
                if cur_centroid.shape != vec.shape:
                    rejected += 1
                    continue
                if _cosine_sim(vec, cur_centroid) < OUTLIER_SIM_THRESHOLD:
                    rejected += 1
                    continue
                prior_weight = float(min(int(existing["sample_count"]), MAX_WEIGHT_SAMPLES))
                updated = _l2_normalize(cur_centroid * prior_weight + vec)
                if updated is None:
                    rejected += 1
                    continue
                existing["centroid"] = updated
                existing["sample_count"] = int(existing["sample_count"]) + 1
                existing["total_sec"] = float(existing["total_sec"]) + dur
                existing["updated_at"] = _utc_now_iso()
            else:
                self._profiles[clean_name] = {
                    "centroid": vec,
                    "sample_count": 1,
                    "total_sec": dur,
                    "updated_at": _utc_now_iso(),
                }
            accepted += 1

        total_samples = (
            int(self._profiles[clean_name]["sample_count"])
            if clean_name in self._profiles
            else 0
        )
        return {
            "accepted": accepted,
            "rejected": rejected,
            "total_samples": total_samples,
        }

    def match_clusters(
        self,
        cluster_centroids: dict[str, np.ndarray],
        attendee_names: list[str] | None = None,
        threshold: float = MATCH_THRESHOLD,
    ) -> dict[str, tuple[str, float]]:
        """클러스터 대표 벡터를 등록된 성문과 탐욕적 1대1 매칭합니다.

        반환값은 {cluster_key: (matched_name, raw_cosine_sim)} 입니다.
        """
        if not cluster_centroids or not self._profiles:
            return {}

        attendee_norm = {
            a.strip().casefold() for a in (attendee_names or []) if isinstance(a, str) and a.strip()
        }

        candidates: list[tuple[float, float, str, str]] = []
        for cluster_key, raw_vec in cluster_centroids.items():
            c_vec = _l2_normalize(raw_vec)
            if c_vec is None:
                continue
            for prof_name, prof in self._profiles.items():
                p_vec = prof["centroid"]
                if p_vec.shape != c_vec.shape:
                    continue
                raw_sim = _cosine_sim(c_vec, p_vec)
                bonus = ATTENDEE_BONUS if prof_name.strip().casefold() in attendee_norm else 0.0
                score = raw_sim + bonus
                if score >= threshold:
                    candidates.append((score, raw_sim, cluster_key, prof_name))

        candidates.sort(key=lambda x: (-x[0], -x[1], x[2], x[3]))

        matched: dict[str, tuple[str, float]] = {}
        used_clusters: set[str] = set()
        used_profiles: set[str] = set()
        for _, raw_sim, cluster_key, prof_name in candidates:
            if cluster_key in used_clusters or prof_name in used_profiles:
                continue
            matched[cluster_key] = (prof_name, float(raw_sim))
            used_clusters.add(cluster_key)
            used_profiles.add(prof_name)
        return matched


def extract_and_enroll_from_wav(
    store: VoiceprintStore,
    wav16k: Path,
    name: str,
    spans: list[tuple[float, float]],
    embedder=None,
) -> dict:
    """WAV 파일의 단독 발화 구간들에서 임베딩을 추출해 성문 저장소에 학습합니다."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("화자 이름이 비어 있습니다")

    eligible: list[tuple[float, float]] = []
    pre_rejected = 0
    for s, e in spans:
        if (float(e) - float(s)) >= MIN_ENROLL_SEC:
            eligible.append((float(s), float(e)))
        else:
            pre_rejected += 1

    if not eligible:
        existing = next((p for p in store.list_profiles() if p["name"] == clean_name), None)
        return {
            "accepted": 0,
            "rejected": pre_rejected,
            "total_samples": int(existing["sample_count"]) if existing else 0,
        }

    if embedder is None:
        embedder = diarize.make_embedder()

    vectors: list[tuple[np.ndarray, float]] = []
    for s, e in eligible:
        seg = read_segment(wav16k, s, e)
        emb = diarize.extract_embedding(embedder, seg)
        if emb is None:
            pre_rejected += 1
            continue
        vectors.append((emb, e - s))

    res = store.enroll_vectors(clean_name, vectors)
    res["rejected"] += pre_rejected
    return res
