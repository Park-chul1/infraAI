"""Decode one comma-separated source table before publishing its immutable version."""

import base64
import binascii
import csv
import hashlib
import io

from .intake import import_packet


MAX_BYTES = 512 * 1024
MAX_ROWS = 10000
MAX_COLUMNS = 256
MAX_KEYS_BYTES = 2 * 1024 * 1024


def import_csv_packet(state, payload):
    if not isinstance(payload, dict):
        raise ValueError("CSV 반입 정보를 확인하세요.")
    for key in ("source_id", "version", "table", "filename"):
        if not isinstance(payload.get(key), str) or not payload[key].strip():
            raise ValueError(f"{key} 값을 입력하세요.")
    if "project_id" in payload and payload["project_id"] != state["project_id"]:
        raise ValueError("다른 사업의 CSV입니다.")
    encoding = payload.get("encoding")
    if encoding not in ("utf-8-sig", "cp949"):
        raise ValueError("UTF-8 또는 CP949 인코딩을 선택하세요.")
    encoded = payload.get("file_base64")
    if not isinstance(encoded, str) or not 0 < len(encoded) <= 4 * ((MAX_BYTES + 2) // 3):
        raise ValueError("1바이트 이상 512 KiB 이하의 CSV 파일을 선택하세요.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("CSV 파일 데이터가 손상됐습니다.") from exc
    if len(raw) > MAX_BYTES:
        raise ValueError("CSV는 512 KiB 이하만 등록할 수 있습니다.")
    try:
        content = raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ValueError("선택한 인코딩으로 CSV를 읽을 수 없습니다.") from exc
    if "\x00" in content:
        raise ValueError("CSV에 NUL 문자가 있습니다. 파일 형식과 인코딩을 확인하세요.")
    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    rows = []
    try:
        headers = next(reader, [])
        if not 0 < len(headers) <= MAX_COLUMNS or any(not key.strip() for key in headers):
            raise ValueError("첫 행에 빈 열 이름 없이 최대 256개 헤더를 입력하세요.")
        if len({key.strip() for key in headers}) != len(headers):
            raise ValueError("CSV 헤더에 중복된 열 이름이 있습니다.")
        header_bytes = sum(len(key.encode("utf-8")) for key in headers)
        for ordinal, cells in enumerate(reader, 1):
            if len(cells) != len(headers):
                raise ValueError(f"데이터 {ordinal}번 행의 열 개수가 헤더와 다릅니다.")
            if ordinal > MAX_ROWS or header_bytes * ordinal > MAX_KEYS_BYTES:
                raise ValueError("표 크기 제한을 초과했습니다. 더 작은 자료 단위로 나눠 주세요.")
            rows.append({"table": payload["table"], "row_id": str(ordinal),
                         "values": dict(zip(headers, cells))})
    except csv.Error as exc:
        raise ValueError(f"CSV의 {reader.line_num}번째 줄에서 인용부호 또는 필드 길이를 확인하세요.") from exc
    if not rows:
        raise ValueError("CSV에 데이터 행이 없습니다.")
    digest = hashlib.sha256(raw).hexdigest()
    return import_packet(state, {
        "source_id": payload["source_id"], "version": payload["version"], "rows": rows,
        "original_sha256": digest, "headers": headers,
        "packet_file": {"filename": payload["filename"], "size_bytes": len(raw),
                        "sha256": digest, "encoding": encoding, "format": "csv"},
    })
