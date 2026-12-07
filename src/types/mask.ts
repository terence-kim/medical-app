// ── Shared Mask type used by App, MaskPanel, CornerstoneViewer, VTKViewer ────
import huPresets from '../../shared/hu-presets.json';

export interface Mask {
    id:           string;
    name:         string;
    /** RGB 0-255 */
    color:        [number, number, number];
    colorCss:     string;
    visible:      boolean;
    locked:       boolean;
    /** 1-indexed Cornerstone segment index (must be unique per mask) */
    segmentIndex: number;
    /** Default HU range for the selective brush */
    huMin:        number;
    huMax:        number;
    /** true = HU 만으로는 장기를 구분할 수 없는 참고용 범위 (근육·혈액·조영 증강과 겹침) */
    huReference?: boolean;
}

/** shared/hu-presets.json 에서 HU 범위를 읽는다 (프론트/백엔드 단일 출처). */
export function huPreset(id: string): { huMin: number; huMax: number; huReference: boolean } {
    const p = huPresets.presets.find(x => x.id === id);
    if (!p) throw new Error(`HU preset not found: ${id}`);
    return { huMin: p.huMin, huMax: p.huMax, huReference: p.reference };
}

export const DEFAULT_MASKS: Mask[] = [
    { id: 'bone',   name: 'bone',             color: [255, 128, 153], colorCss: '#FF8099', visible: true,  locked: false, segmentIndex: 1, ...huPreset('bone')   },
    { id: 'liver',  name: 'liver',             color: [224, 120,  64], colorCss: '#E07840', visible: true,  locked: false, segmentIndex: 2, ...huPreset('liver')  },
    { id: 'kidney', name: 'kidney',            color: [224,  64,  64], colorCss: '#E04040', visible: true,  locked: false, segmentIndex: 3, ...huPreset('kidney') },
    { id: 'lung',   name: 'lung',              color: [ 80, 190, 255], colorCss: '#50BEFF', visible: true,  locked: false, segmentIndex: 4, ...huPreset('lung')   },
    { id: 'spleen', name: 'spleen',            color: [160,  64, 204], colorCss: '#A040CC', visible: true,  locked: false, segmentIndex: 5, ...huPreset('spleen') },
    { id: 'heart',  name: 'heart',             color: [255, 102, 153], colorCss: '#FF6699', visible: true,  locked: false, segmentIndex: 6, ...huPreset('heart')  },
    { id: 'fat',    name: 'fat',               color: [180, 220,  80], colorCss: '#B4DC50', visible: true,  locked: false, segmentIndex: 7, ...huPreset('fat')    },
    { id: 'custom', name: 'Custom',            color: [200,  80, 255], colorCss: '#C850FF', visible: true,  locked: false, segmentIndex: 8, ...huPreset('custom') },
];
