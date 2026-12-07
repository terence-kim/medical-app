"""
MediSeg 로컬 세그멘테이션 백엔드 v3.1  —  연구용(RUO), 진단 목적 사용 금지
════════════════════════════════════════════════════════════════════════════
두 가지 세그멘테이션 모드:

[1] HU 임계값 분할 (항상 사용 가능, CPU, 즉각적)
    POST /segment
    - shared/hu-presets.json 의 HU 범위 + 형태학적 필터링 + 연결성분 분석
    - 뼈/폐/지방 외 연부조직 범위는 서로 겹치므로 결과는 참고용

[2] TotalSegmentator 분할 (설치 필요, CPU/GPU)
    POST /segment/ai  — DICOM 파일 업로드 (프론트엔드에서 익명화 후 전송)
    - pip install TotalSegmentator   (SimpleITK 포함)
    - 결과는 원본 DICOM 격자(슬라이스×행×열)로 리샘플링해서 반환 → 축/방향 정합

보안 기본값:
    - 127.0.0.1 에만 바인딩 (같은 망의 다른 PC 에서 접근 불가)
    - CORS 는 로컬 개발 서버 출처만 허용 (MEDISEG_ALLOWED_ORIGINS 로 변경)
    - 업로드 파일명은 사용하지 않음 (UUID 로 저장), 크기 제한

실행:
    cd d:\\medicare\\medical-app
    py -m uvicorn backend.main:app --host 127.0.0.1 --port 8765 --reload
"""

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel
from typing import List, Optional
from pathlib import Path
import numpy as np
import base64
import json
import time
import logging
import os
import tempfile
import shutil
import uuid
import zlib
import gc

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mediseg")

BACKEND_VERSION = "3.1.0"

app = FastAPI(title="MediSeg Backend (RUO)", version=BACKEND_VERSION)

_DEFAULT_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://localhost:4173,http://127.0.0.1:4173"
)
ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get("MEDISEG_ALLOWED_ORIGINS", _DEFAULT_ORIGINS).split(",") if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

# 업로드 제한
MAX_UPLOAD_FILES      = int(os.environ.get("MEDISEG_MAX_FILES", "3000"))
MAX_UPLOAD_FILE_BYTES = int(os.environ.get("MEDISEG_MAX_FILE_MB", "64")) * 1024 * 1024
MAX_UPLOAD_TOTAL      = int(os.environ.get("MEDISEG_MAX_TOTAL_MB", "2048")) * 1024 * 1024

# ════════════════════════════════════════════════════════════════════════════
# HU 규칙 — shared/hu-presets.json (프론트엔드와 단일 출처)
# ════════════════════════════════════════════════════════════════════════════
_PRESETS_PATH = Path(__file__).resolve().parent.parent / "shared" / "hu-presets.json"
with open(_PRESETS_PATH, encoding="utf-8") as _fp:
    _PRESETS = json.load(_fp)

_by_id = {p["id"]: p for p in _PRESETS["presets"]}
# 우선순위 낮은 것 먼저 → 나중 규칙이 덮어씀
HU_RULES_ORDERED = [
    (_by_id[i]["segmentIndex"], _by_id[i]["huMin"], _by_id[i]["huMax"], i)
    for i in _PRESETS["backendOrder"]
]


# ════════════════════════════════════════════════════════════════════════════
# 형태학적 후처리 유틸
# ════════════════════════════════════════════════════════════════════════════

def apply_morphological_cleanup(label: np.ndarray, seg_idx: int, min_size: int = 50) -> np.ndarray:
    """
    특정 레이블에 대해:
    1. Opening(침식+팽창)으로 작은 고립 영역 제거
    2. 연결성분 분석으로 min_size 미만 픽셀 제거
    """
    try:
        from scipy.ndimage import binary_erosion, binary_dilation, label as ndlabel
        mask = (label == seg_idx)
        if not mask.any():
            return label
        mask = binary_erosion(mask, iterations=1)
        mask = binary_dilation(mask, iterations=1)
        labeled, n = ndlabel(mask)
        if n > 0:
            sizes = np.bincount(labeled.ravel())
            sizes[0] = 0
            valid = sizes >= min_size
            mask = valid[labeled]
        result = label.copy()
        result[label == seg_idx] = 0
        result[mask] = seg_idx
        return result
    except Exception as e:
        logger.debug(f"morphological cleanup skipped: {e}")
        return label


def segment_slice_v3(pixel_data: np.ndarray, rows: int, cols: int) -> np.ndarray:
    """단일 슬라이스 HU 임계값 분할 + 형태학적 후처리."""
    hu = pixel_data.reshape(rows, cols).astype(np.float32)
    label = np.zeros((rows, cols), dtype=np.uint8)

    for seg_idx, hu_min, hu_max, _ in HU_RULES_ORDERED:
        mask = (hu >= hu_min) & (hu <= hu_max)
        label[mask] = seg_idx

    for preset_id in ("lung", "liver", "bone", "spleen"):
        label = apply_morphological_cleanup(label, _by_id[preset_id]["segmentIndex"], min_size=30)

    # 주의: 이전 버전의 '결절 의심' 규칙(폐 주변 -300~-100 HU)은 제거했다.
    # 고형 결절을 놓치고 흉막 경계 부분용적을 대량으로 잡는 등 임상적으로 타당하지 않으며,
    # 병변 검출 표시는 의료기기(진단 보조) 해당성 문제를 만든다.
    return label.flatten()


# ════════════════════════════════════════════════════════════════════════════
# TotalSegmentator 연동
# ════════════════════════════════════════════════════════════════════════════

def check_totalsegmentator() -> dict:
    """TotalSegmentator 설치 여부와 버전 반환"""
    try:
        import totalsegmentator  # noqa: F401
        try:
            from importlib.metadata import version as _pkg_version
            version = _pkg_version("TotalSegmentator")
        except Exception:
            version = "unknown"
        return {"available": True, "version": version}
    except ImportError:
        return {
            "available": False,
            "message": "TotalSegmentator가 설치되지 않았습니다.",
            "install": "pip install TotalSegmentator",
        }


# TotalSegmentator(v2, task=total) 클래스명 → segmentIndex
# 'subcutaneous_fat' 는 total 태스크가 아니라 상용 라이선스가 필요한 tissue_types 태스크 소속이라 제외.
def _build_ts_map() -> dict:
    m: dict = {}
    bone = (
        [f"vertebrae_{p}{i}" for p, n in (("C", 7), ("T", 12), ("L", 5)) for i in range(1, n + 1)]
        + ["vertebrae_S1", "sacrum", "hip_left", "hip_right", "femur_left", "femur_right",
           "humerus_left", "humerus_right", "scapula_left", "scapula_right",
           "clavicula_left", "clavicula_right", "sternum", "costal_cartilages", "skull"]
        + [f"rib_{s}_{i}" for s in ("left", "right") for i in range(1, 13)]
    )
    for name in bone:
        m[name] = 1
    m.update({
        "liver": 2,
        "kidney_left": 3, "kidney_right": 3,
        "lung_upper_lobe_left": 4, "lung_lower_lobe_left": 4,
        "lung_upper_lobe_right": 4, "lung_middle_lobe_right": 4, "lung_lower_lobe_right": 4,
        "lung_left": 4, "lung_right": 4,   # v1 호환
        "spleen": 5,
        "heart": 6,
    })
    return m


TS_ORGAN_MAP = _build_ts_map()


def _read_dicom_series(dicom_dir: str):
    """SimpleITK 로 가장 큰 시리즈를 읽는다. (이미지, 시리즈 수) 반환."""
    import SimpleITK as sitk

    reader = sitk.ImageSeriesReader()
    series_ids = reader.GetGDCMSeriesIDs(dicom_dir) or []
    if not series_ids:
        raise ValueError("업로드한 파일에서 DICOM 시리즈를 찾지 못했습니다.")
    best = max(series_ids, key=lambda s: len(reader.GetGDCMSeriesFileNames(dicom_dir, s)))
    reader.SetFileNames(reader.GetGDCMSeriesFileNames(dicom_dir, best))
    return reader.Execute(), len(series_ids)


TS_INPUT_SPACING_MM = float(os.environ.get("MEDISEG_TS_SPACING_MM", "1.5"))


def _downsample_for_ts(ref):
    """원본 CT 를 TS_INPUT_SPACING_MM 등방성, int16 으로 리샘플 (원본보다 촘촘하게 만들지는 않음)."""
    import SimpleITK as sitk

    spacing = ref.GetSpacing()
    size = ref.GetSize()
    new_spacing = [max(TS_INPUT_SPACING_MM, s) for s in spacing]
    new_size = [max(1, int(round(sz * sp / nsp))) for sz, sp, nsp in zip(size, spacing, new_spacing)]
    return sitk.Resample(
        ref, new_size, sitk.Transform(), sitk.sitkLinear,
        ref.GetOrigin(), new_spacing, ref.GetDirection(), -1024, sitk.sitkInt16,
    )


def _is_out_of_memory(e: BaseException) -> bool:
    return isinstance(e, MemoryError) or "not enough memory" in str(e) or "out of memory" in str(e).lower()


def _run_totalsegmentator_sync(tmp: str) -> dict:
    """
    (스레드에서 실행) DICOM → NIfTI → TotalSegmentator → 원본 DICOM 격자로 리샘플.

    반환 레이블맵은 SimpleITK 배열 순서 [slice, row, col] 로, 각 슬라이스의 행/열은
    DICOM 픽셀 저장 순서와 같다. NIfTI(RAS) ↔ DICOM(LPS) 축 차이는 SimpleITK 리샘플이
    물리 좌표로 처리하므로 프론트엔드는 z 위치만 맞추면 된다.
    """
    import SimpleITK as sitk
    from totalsegmentator.python_api import totalsegmentator as run_ts

    dicom_dir = os.path.join(tmp, "dicom")
    ref, series_count = _read_dicom_series(dicom_dir)

    # TotalSegmentator 입력은 1.5mm 등방성으로 미리 줄인다.
    # 원본(예: 512×512×600, 0.7×0.7×0.5mm)을 그대로 넘기면 TS 내부에서 float64 로 통째로
    # 읽어 수 GB 를 쓰고, 16GB PC 에서도 메모리 부족이 난다. fast 모드는 어차피 3mm 로
    # 추론하므로 정확도 손실은 없고, 결과는 아래에서 원본 격자(ref)로 다시 리샘플한다.
    work = _downsample_for_ts(ref)
    ct_path = os.path.join(tmp, "ct.nii.gz")
    sitk.WriteImage(work, ct_path)
    logger.info(f"[TotalSegmentator] 입력 {ref.GetSize()} → {work.GetSize()} (1.5mm, int16)")
    del work
    gc.collect()

    output_dir = os.path.join(tmp, "output")
    os.makedirs(output_dir, exist_ok=True)

    roi_subset = sorted(TS_ORGAN_MAP.keys())
    try:
        from totalsegmentator.map_to_binary import class_map
        valid = set(class_map["total"].values())
        roi_subset = [n for n in roi_subset if n in valid]
    except Exception:
        roi_subset = None   # 버전 차이로 목록 확인 불가 → 전체 실행

    logger.info(f"[TotalSegmentator] 분할 시작 (fast=True, roi={len(roi_subset) if roi_subset else 'all'})")
    t0 = time.time()
    run_ts(
        input=ct_path,
        output=output_dir,
        task="total",
        fast=True,
        roi_subset=roi_subset,
        statistics=False,
        radiomics=False,
        preview=False,
        verbose=False,
    )
    elapsed = time.time() - t0
    logger.info(f"[TotalSegmentator] 완료: {elapsed:.1f}s")

    size = ref.GetSize()   # (cols, rows, slices)
    combined = np.zeros((size[2], size[1], size[0]), dtype=np.uint8)
    found = 0
    for nii_file in sorted(os.listdir(output_dir)):
        if not nii_file.endswith(".nii.gz"):
            continue
        seg_idx = TS_ORGAN_MAP.get(nii_file[: -len(".nii.gz")])
        if seg_idx is None:
            continue
        seg = sitk.ReadImage(os.path.join(output_dir, nii_file))
        seg = sitk.Resample(seg, ref, sitk.Transform(), sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8)
        arr = sitk.GetArrayViewFromImage(seg)
        if arr.shape != combined.shape:
            continue
        # 뼈(1)를 우선: 다른 장기가 이미 칠해진 뼈를 덮어쓰지 않게 한다
        if seg_idx == 1:
            combined[arr > 0] = 1
        else:
            combined[(arr > 0) & (combined != 1)] = seg_idx
        found += 1

    if found == 0:
        raise ValueError("TotalSegmentator 출력에서 매핑 가능한 장기를 찾지 못했습니다.")

    z_positions = [float(ref.TransformIndexToPhysicalPoint((0, 0, k))[2]) for k in range(size[2])]

    return {
        "duration_s": elapsed,
        "shape": [int(size[2]), int(size[1]), int(size[0])],   # [slices, rows, cols]
        "z_positions": z_positions,
        "series_count": series_count,
        "encoding": "zlib",
        "data_b64": base64.b64encode(zlib.compress(combined.tobytes(), 6)).decode(),
        "ts_version": check_totalsegmentator().get("version", "unknown"),
    }


async def _save_uploads(files: List[UploadFile], dest_dir: str) -> int:
    """업로드 파일을 UUID 이름으로 저장 (원본 파일명은 PHI 를 포함할 수 있고 경로 조작 위험이 있음)."""
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(413, f"파일 수가 너무 많습니다 (최대 {MAX_UPLOAD_FILES}개).")
    total = 0
    for f in files:
        content = await f.read(MAX_UPLOAD_FILE_BYTES + 1)
        if len(content) > MAX_UPLOAD_FILE_BYTES:
            raise HTTPException(413, "파일 하나의 크기가 제한을 넘었습니다.")
        total += len(content)
        if total > MAX_UPLOAD_TOTAL:
            raise HTTPException(413, "업로드 전체 크기가 제한을 넘었습니다.")
        with open(os.path.join(dest_dir, f"{uuid.uuid4().hex}.dcm"), "wb") as fp:
            fp.write(content)
    return total


# ════════════════════════════════════════════════════════════════════════════
# Request / Response 모델
# ════════════════════════════════════════════════════════════════════════════

class SliceInput(BaseModel):
    slice_index:    int
    rows:           int
    columns:        int
    pixel_data_b64: str
    spacing_row:    Optional[float] = 1.0
    spacing_col:    Optional[float] = 1.0


class SegmentRequest(BaseModel):
    slices: List[SliceInput]


class SliceResult(BaseModel):
    slice_index: int
    mask_b64:    str


class SegmentResponse(BaseModel):
    results:        List[SliceResult]
    failed_slices:  List[int]
    duration_ms:    float
    model:          str
    label_info:     dict
    presets_version: str


LABEL_INFO = {
    "0": "배경",
    "1": "뼈",
    "2": "간 (HU 참고용)",
    "3": "신장 (HU 참고용)",
    "4": "폐",
    "5": "비장 (HU 참고용)",
    "6": "심장 (HU 참고용)",
    "7": "지방",
}


# ════════════════════════════════════════════════════════════════════════════
# API 엔드포인트
# ════════════════════════════════════════════════════════════════════════════

@app.get("/health")
def health():
    return {
        "status": "ok",
        "version": BACKEND_VERSION,
        "intended_use": "RUO",
        "totalsegmentator": check_totalsegmentator(),
    }


@app.get("/ai-status")
def ai_status():
    """TotalSegmentator 설치 여부 확인"""
    return check_totalsegmentator()


@app.post("/segment", response_model=SegmentResponse)
def segment(req: SegmentRequest):
    """HU 임계값 기반 세그멘테이션 (동기 함수 → FastAPI 가 스레드풀에서 실행)"""
    t0 = time.time()
    if not req.slices:
        raise HTTPException(400, "슬라이스 데이터가 없습니다.")
    logger.info(f"[HU-Segment] {len(req.slices)}개 슬라이스")

    results: List[SliceResult] = []
    failed: List[int] = []
    for sl in req.slices:
        try:
            raw = base64.b64decode(sl.pixel_data_b64)
            pd  = np.frombuffer(raw, dtype=np.float32).copy()
            mask = segment_slice_v3(pd, sl.rows, sl.columns)
        except Exception as e:
            # 실패한 슬라이스는 빈 마스크로 두되, 조용히 넘기지 않고 응답에 표시한다.
            logger.error(f"Slice {sl.slice_index} 오류: {e}")
            failed.append(sl.slice_index)
            mask = np.zeros(sl.rows * sl.columns, dtype=np.uint8)
        results.append(SliceResult(
            slice_index=sl.slice_index,
            mask_b64=base64.b64encode(mask.astype(np.uint8).tobytes()).decode(),
        ))

    duration_ms = (time.time() - t0) * 1000
    logger.info(f"[HU-Segment] 완료: {duration_ms:.1f}ms (실패 {len(failed)})")
    return SegmentResponse(
        results=results,
        failed_slices=failed,
        duration_ms=duration_ms,
        model=f"MediSeg-HU-{BACKEND_VERSION}",
        label_info=LABEL_INFO,
        presets_version=_PRESETS.get("version", ""),
    )


@app.post("/segment/ai")
async def segment_ai(files: List[UploadFile] = File(...)):
    """
    TotalSegmentator 세그멘테이션.
    - DICOM 파일들을 multipart/form-data 로 업로드 (프론트엔드에서 익명화)
    - 무거운 작업은 스레드에서 실행해 /health 등 다른 요청을 막지 않는다
    """
    ts = check_totalsegmentator()
    if not ts["available"]:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "TotalSegmentator가 설치되지 않았습니다.",
                "install": "pip install TotalSegmentator",
                "note": "GPU가 없으면 fast 모드로 CPU 실행 (약 3~10분 소요)",
            },
        )

    tmp = tempfile.mkdtemp(prefix="mediseg_ts_")
    try:
        dicom_dir = os.path.join(tmp, "dicom")
        os.makedirs(dicom_dir)
        await _save_uploads(files, dicom_dir)
        result = await run_in_threadpool(_run_totalsegmentator_sync, tmp)
        return JSONResponse(content={
            "model": "TotalSegmentator (task=total, fast)",
            "model_version": result.pop("ts_version"),
            "backend_version": BACKEND_VERSION,
            "label_info": LABEL_INFO,
            **result,
        })
    except HTTPException:
        raise
    except ImportError as e:
        logger.error(f"[AI-Segment] 의존성 누락: {e}")
        raise HTTPException(500, {"error": "백엔드 의존성이 없습니다 (SimpleITK / TotalSegmentator). 서버 로그를 확인하세요."})
    except ValueError as e:
        raise HTTPException(422, {"error": str(e)})
    except Exception as e:   # MemoryError 포함
        if _is_out_of_memory(e):
            logger.error(f"[AI-Segment] 메모리 부족: {e}")
            raise HTTPException(507, {"error": (
                "메모리가 부족해 AI 분할을 끝내지 못했습니다. 다른 프로그램(브라우저 탭 등)을 닫고 다시 시도하세요. "
                "계속 실패하면 MEDISEG_TS_SPACING_MM=2.0 으로 백엔드를 다시 시작해 입력 해상도를 낮출 수 있습니다."
            )})
        # 내부 경로·스택 정보는 응답에 넣지 않고 서버 로그에만 남긴다.
        logger.error(f"[AI-Segment] 오류: {e}", exc_info=True)
        raise HTTPException(500, {"error": "AI 세그멘테이션 중 오류가 발생했습니다. 서버 로그를 확인하세요."})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        gc.collect()   # 실패 후에도 수 GB 를 쥐고 있지 않도록


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765, reload=False)
