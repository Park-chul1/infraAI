"""보수 전·후 조사를 별도 사업으로 나누기.

A follow-up survey (보수 후, 재조사) starts as a new project that copies the register
side of the source project — 사업 정보, 시설 대장, 원본 자료, 열 매핑, 코드표 — and
none of the survey side (주행·관측·후보·검수 판본). The source project is only read, so
an approved 보수 전 report can never be overwritten by the later survey.
"""
from copy import deepcopy

PHASES = ("보수전", "보수후", "재조사")
COPIED = ("assets", "sources", "mappings", "code_labels", "asset_history")


def derive_state(source, source_revision, phase, release_id=None):
    if phase not in PHASES:
        raise ValueError("조사 구분은 보수전·보수후·재조사 중 하나입니다.")
    if release_id is not None:
        release = source.get("releases", {}).get(release_id)
        if not release or release.get("status") not in ("approved", "conditional"):
            raise ValueError("복사할 승인 판본을 찾을 수 없습니다.")
        base = release
    else:
        base = source
    state = {key: deepcopy(base[key]) for key in COPIED if base.get(key)}
    info = dict(base.get("project_info") or source.get("project_info") or {})
    state["project_info"] = info
    state["derived_from"] = {"project_id": source.get("project_id"), "revision": source_revision,
                             "release_id": release_id, "phase": phase}
    return state
