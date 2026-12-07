// 측정값 단위 처리 — PixelSpacing 이 없을 때 mm 로 조용히 가정하지 않는다.

/** PixelSpacing 이 있는지 확인. 없으면 측정값을 mm 로 표시하면 안 된다 (조용한 1mm 가정 금지). */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function pixelSpacingOf(image: any): { col: number; row: number; known: boolean } {
    const col = Number(image?.columnPixelSpacing);
    const row = Number(image?.rowPixelSpacing);
    const known = Number.isFinite(col) && col > 0 && Number.isFinite(row) && row > 0;
    return known ? { col, row, known } : { col: 1, row: 1, known: false };
}

export function formatDistance(value: number, uncalibrated?: boolean, digits = 1): string {
    return uncalibrated ? `${value.toFixed(digits)} px (보정 안 됨)` : `${value.toFixed(digits)} mm`;
}

export function formatArea(areaCm2: number, count: number, uncalibrated?: boolean): string {
    return uncalibrated ? `${count} px² (보정 안 됨)` : `${areaCm2.toFixed(2)} cm²`;
}
