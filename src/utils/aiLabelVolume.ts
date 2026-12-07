/**
 * TotalSegmentator 결과(/segment/ai) 디코딩과 볼륨 격자 매핑.
 *
 * 백엔드는 결과를 원본 DICOM 격자 [slice, row, col] 로 리샘플해서 보낸다.
 * 각 슬라이스의 행/열은 DICOM 픽셀 저장 순서와 같으므로, 프론트엔드는
 * 슬라이스 z 위치만 맞추면 된다 (NIfTI RAS ↔ DICOM LPS 변환은 백엔드에서 끝남).
 */

export interface AILabelVolume {
    /** [slices × rows × cols] uint8 레이블 (segmentIndex) */
    data: Uint8Array;
    slices: number;
    rows: number;
    cols: number;
    /** 각 슬라이스의 환자 좌표 z (mm, DICOM IPP z) */
    zPositions: number[];
    model: string;
    modelVersion: string;
}

interface AIResponse {
    shape: [number, number, number];
    z_positions: number[];
    encoding: string;
    data_b64: string;
    model?: string;
    model_version?: string;
}

function base64ToBytes(b64: string): Uint8Array {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
}

async function inflateZlib(bytes: Uint8Array): Promise<Uint8Array> {
    // DecompressionStream('deflate') = zlib 래퍼가 있는 deflate (Python zlib.compress 와 동일)
    const stream = new Blob([bytes as BlobPart]).stream().pipeThrough(new DecompressionStream('deflate'));
    return new Uint8Array(await new Response(stream).arrayBuffer());
}

export async function decodeAIResponse(json: AIResponse): Promise<AILabelVolume> {
    if (!json || !Array.isArray(json.shape) || typeof json.data_b64 !== 'string') {
        throw new Error('AI 결과 형식이 올바르지 않습니다 (백엔드 버전을 확인하세요).');
    }
    const [slices, rows, cols] = json.shape;
    const raw = base64ToBytes(json.data_b64);
    const data = json.encoding === 'zlib' ? await inflateZlib(raw) : raw;
    if (data.length !== slices * rows * cols) {
        throw new Error(`AI 결과 크기가 맞지 않습니다 (${data.length} ≠ ${slices}×${rows}×${cols}).`);
    }
    if (json.z_positions?.length !== slices) {
        throw new Error('AI 결과에 슬라이스 위치 정보가 없습니다.');
    }
    return {
        data, slices, rows, cols,
        zPositions: json.z_positions,
        model: json.model ?? 'TotalSegmentator',
        modelVersion: json.model_version ?? 'unknown',
    };
}

export interface VolumeGrid {
    /** 볼륨 차원 [cols, rows, slices] (다운샘플 후) */
    dims: [number, number, number];
    /** 볼륨 원점 z (mm) */
    originZ: number;
    /** 볼륨 슬라이스 간격 (mm) */
    spacingZ: number;
    xyScale: number;
    origCols: number;
    origRows: number;
}

/**
 * AI 레이블 볼륨을 3D 뷰어의 (다운샘플된) 볼륨 격자로 옮긴다.
 * z 는 가장 가까운 슬라이스, XY 는 xyScale 간격 최근접 샘플링 (volumeLoader 와 동일 규칙).
 * 격자가 맞지 않으면(행/열 불일치) 에러를 던진다.
 */
export function mapToVolumeGrid(seg: AILabelVolume, grid: VolumeGrid): Uint8Array {
    const [W, H, D] = grid.dims;
    if (seg.rows !== grid.origRows || seg.cols !== grid.origCols) {
        throw new Error(
            `AI 결과(${seg.cols}×${seg.rows})와 현재 영상(${grid.origCols}×${grid.origRows})의 크기가 다릅니다.`,
        );
    }
    const order = seg.zPositions.map((z, i) => ({ z, i })).sort((a, b) => a.z - b.z);
    const tolerance = Math.max(grid.spacingZ, 0.5);
    const out = new Uint8Array(W * H * D);
    const sliceSize = seg.rows * seg.cols;
    let matched = 0;

    let p = 0;
    for (let k = 0; k < D; k++) {
        const z = grid.originZ + k * grid.spacingZ;
        while (p + 1 < order.length && Math.abs(order[p + 1].z - z) <= Math.abs(order[p].z - z)) p++;
        if (Math.abs(order[p].z - z) > tolerance) continue;
        matched++;
        const srcBase = order[p].i * sliceSize;
        const dstBase = k * W * H;
        for (let r = 0; r < H; r++) {
            const srcRow = srcBase + (r * grid.xyScale) * seg.cols;
            const dstRow = dstBase + r * W;
            for (let c = 0; c < W; c++) {
                out[dstRow + c] = seg.data[srcRow + c * grid.xyScale];
            }
        }
    }
    if (matched === 0) {
        throw new Error('AI 결과의 슬라이스 위치가 현재 볼륨과 겹치지 않습니다 (다른 시리즈일 수 있음).');
    }
    return out;
}
