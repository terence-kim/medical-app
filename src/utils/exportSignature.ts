import { APP_NAME, APP_VERSION } from '../config/appInfo';

/**
 * STL 파일 헤더에 소프트웨어 버전과 사용 목적(RUO)을 기록한다.
 * - 바이너리 STL: 앞 80바이트 헤더를 덮어쓴다 ("solid" 로 시작하면 안 됨)
 * - ASCII STL: 첫 줄 "solid <name>" 의 이름 부분을 바꾼다
 * 좌표 단위는 DICOM 환자 좌표(mm)다.
 */
export function signStl<T extends ArrayBuffer | ArrayBufferView | string>(stl: T, organ: string): T {
    const label = `${APP_NAME} ${APP_VERSION} RUO-NOT FOR DIAGNOSTIC USE organ=${organ} units=mm`;
    if (typeof stl === 'string') {
        return stl.replace(/^solid[^\n]*/, `solid ${label.replace(/\s+/g, '_')}`) as T;
    }
    // vtk.js 바이너리 STL 은 DataView 를 반환한다
    const bytes = ArrayBuffer.isView(stl)
        ? new Uint8Array(stl.buffer, stl.byteOffset, stl.byteLength)
        : new Uint8Array(stl as ArrayBuffer);
    if (bytes.length < 84) return stl;
    const header = new Uint8Array(80).fill(0x20);
    const ascii = label.replace(/[^\x20-\x7e]/g, '?').slice(0, 80);
    for (let i = 0; i < ascii.length; i++) header[i] = ascii.charCodeAt(i);
    bytes.set(header, 0);
    return stl;
}
