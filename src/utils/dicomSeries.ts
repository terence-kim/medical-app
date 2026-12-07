import dicomParser from 'dicom-parser';

/**
 * 폴더에 여러 시리즈(스카우트, 다른 위상, 다른 커널 등)가 섞여 있을 때
 * 하나의 볼륨으로 쌓이지 않도록 SeriesInstanceUID 별로 나눈다.
 *
 * Phase 0: 가장 슬라이스가 많은 시리즈 하나를 자동 선택한다.
 * (시리즈 브라우저 UI 는 이후 단계에서 추가)
 */

export interface SeriesInfo {
    seriesUid: string;
    description: string;
    files: File[];
}

export interface SeriesSelection {
    /** 선택된 시리즈의 파일 (슬라이스 법선 방향 위치 오름차순) */
    files: File[];
    selected: SeriesInfo;
    /** 발견된 전체 시리즈 수 */
    seriesCount: number;
    /** DICOM 으로 읽지 못해 제외된 파일 수 */
    skipped: number;
}

const HEADER_BYTES = 256 * 1024;

interface Header {
    file: File;
    seriesUid: string;
    description: string;
    /** 슬라이스 법선(IOP 행×열)에 IPP 를 투영한 값. 없으면 IPP z. */
    position: number;
    instance: number;
}

// dicom-parser 타입 정의에는 options 인자가 빠져 있지만 런타임은 untilTag 를 지원한다
const parseDicomUntil = dicomParser.parseDicom as unknown as (
    bytes: Uint8Array, options: { untilTag: string },
) => ReturnType<typeof dicomParser.parseDicom>;

function parseHeader(bytes: Uint8Array) {
    return parseDicomUntil(bytes, { untilTag: 'x7fe00010' });
}

async function readHeader(file: File): Promise<Header | null> {
    let ds: ReturnType<typeof dicomParser.parseDicom>;
    try {
        ds = parseHeader(new Uint8Array(await file.slice(0, HEADER_BYTES).arrayBuffer()));
    } catch {
        try {
            ds = parseHeader(new Uint8Array(await file.arrayBuffer()));
        } catch {
            return null;
        }
    }
    // 픽셀 데이터가 없는 파일(DICOMDIR, SR 등)은 영상 시리즈가 아님
    if (!ds.uint16('x00280010')) return null;

    const ipp = (ds.string('x00200032') ?? '').split('\\').map(parseFloat);
    const iop = (ds.string('x00200037') ?? '').split('\\').map(parseFloat);
    let position = Number.isFinite(ipp[2]) ? ipp[2] : 0;
    if (ipp.length === 3 && ipp.every(Number.isFinite) && iop.length === 6 && iop.every(Number.isFinite)) {
        const n = [
            iop[1] * iop[5] - iop[2] * iop[4],
            iop[2] * iop[3] - iop[0] * iop[5],
            iop[0] * iop[4] - iop[1] * iop[3],
        ];
        position = n[0] * ipp[0] + n[1] * ipp[1] + n[2] * ipp[2];
    }
    return {
        file,
        seriesUid: ds.string('x0020000e') ?? '',
        description: ds.string('x0008103e') ?? '',
        position,
        instance: parseInt(ds.string('x00200013') ?? '0', 10) || 0,
    };
}

export async function selectPrimarySeries(files: File[]): Promise<SeriesSelection | null> {
    const headers: Header[] = [];
    let skipped = 0;
    for (let i = 0; i < files.length; i++) {
        const h = await readHeader(files[i]);
        if (h) headers.push(h); else skipped++;
        if (i % 32 === 31) await new Promise<void>(r => setTimeout(r, 0));
    }
    if (headers.length === 0) return null;

    const groups = new Map<string, Header[]>();
    for (const h of headers) {
        const g = groups.get(h.seriesUid);
        if (g) g.push(h); else groups.set(h.seriesUid, [h]);
    }
    const [seriesUid, members] = [...groups.entries()].sort((a, b) => b[1].length - a[1].length)[0];
    members.sort((a, b) => a.position - b.position || a.instance - b.instance);

    const selected: SeriesInfo = {
        seriesUid,
        description: members[0].description,
        files: members.map(m => m.file),
    };
    return { files: selected.files, selected, seriesCount: groups.size, skipped };
}
