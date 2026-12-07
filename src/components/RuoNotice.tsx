/**
 * 연구용(RUO) 사용 목적 고지.
 * - RuoBanner: 화면에 항상 보이는 얇은 띠 (버전 포함)
 * - RuoConsentModal: 최초 실행 시 사용 목적과 한계를 확인받는 모달
 *
 * 고지 문구를 바꾸면 ACK_KEY 의 버전을 올려 사용자에게 다시 확인받는다.
 */
import { useState } from 'react';
import { APP_NAME, APP_VERSION, RUO_NOTICE_KO } from '../config/appInfo';

const ACK_KEY = 'mediseg.ruoAck.v1';

function readAck(): boolean {
    try { return localStorage.getItem(ACK_KEY) !== null; } catch { return false; }
}

export function RuoBanner() {
    return (
        <div
            role="note"
            className="h-5 shrink-0 flex items-center justify-center gap-2 bg-amber-950/70 border-b border-amber-800/60 text-amber-200 text-[11px] select-none">
            <span className="font-semibold">⚠ {RUO_NOTICE_KO}</span>
            <span className="text-amber-400/70">· 모든 분할·측정 결과는 사용자가 직접 확인해야 합니다 · {APP_NAME} v{APP_VERSION}</span>
        </div>
    );
}

export function RuoConsentModal() {
    const [acked, setAcked] = useState(readAck);
    const [checked, setChecked] = useState(false);
    if (acked) return null;

    const accept = () => {
        try { localStorage.setItem(ACK_KEY, new Date().toISOString()); } catch { /* 저장 불가 환경: 이번 세션만 */ }
        setAcked(true);
    };

    return (
        <div className="fixed inset-0 z-[60] bg-black/75 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="ruo-title">
            <div className="bg-[#16162a] border border-amber-700/60 rounded-xl p-6 w-[520px] max-w-full shadow-2xl text-[13px] text-slate-200">
                <h2 id="ruo-title" className="text-base font-bold text-amber-300 mb-3">사용 전 확인 — 연구용 소프트웨어</h2>
                <p className="mb-3 text-slate-300">
                    {APP_NAME} v{APP_VERSION} 은 <b className="text-white">연구용(Research Use Only)</b> 소프트웨어이며
                    의료기기로 허가·인증받지 않았습니다.
                </p>
                <ul className="list-disc pl-5 space-y-1.5 mb-4 text-slate-300">
                    <li>진단, 치료, 수술 계획 등 <b className="text-white">임상 의사결정에 사용할 수 없습니다.</b></li>
                    <li>자동 분할(HU 임계값·AI) 결과와 측정값에는 오류가 있을 수 있으며, 반드시 사용자가 확인해야 합니다.</li>
                    <li>연부조직 장기의 HU 범위는 참고용이며 장기를 정확히 구분하지 못합니다.</li>
                    <li>STL 등 내보낸 파일은 정확도 검증 전이므로 수술 가이드·임플란트 제작에 쓰지 마세요.</li>
                    <li>가능하면 익명화된 영상만 사용하세요. AI 분할 시 영상은 이 PC 의 로컬 서버로만 전송됩니다.</li>
                </ul>
                <label className="flex items-start gap-2 mb-4 cursor-pointer">
                    <input type="checkbox" className="mt-0.5" checked={checked} onChange={e => setChecked(e.target.checked)} />
                    <span>위 내용을 이해했으며 연구 목적으로만 사용하겠습니다.</span>
                </label>
                <div className="flex justify-end">
                    <button
                        onClick={accept}
                        disabled={!checked}
                        className="px-4 py-1.5 rounded bg-amber-600 hover:bg-amber-500 text-white font-semibold disabled:opacity-40 disabled:cursor-not-allowed">
                        확인하고 시작
                    </button>
                </div>
            </div>
        </div>
    );
}
