/**
 * 앱 식별·사용 목적 정보의 단일 출처.
 * 화면 배너, 리포트, 내보내기 파일(STL, .medseg)에 같은 값을 기록해 추적성을 확보한다.
 */
import pkg from '../../package.json';

export const APP_NAME = 'MediSeg';
export const APP_VERSION: string = pkg.version;

/** 사용 목적 고지 (한국어) */
export const RUO_NOTICE_KO = '연구용(RUO) — 진단·치료 목적으로 사용할 수 없습니다';
/** 사용 목적 고지 (영문, 파일 헤더 등 ASCII 전용 위치용) */
export const RUO_NOTICE_EN = 'For Research Use Only. Not for diagnostic or therapeutic use.';

/** 파일 헤더·리포트에 넣을 한 줄 식별 문자열 */
export const APP_SIGNATURE = `${APP_NAME} ${APP_VERSION} (RUO)`;
