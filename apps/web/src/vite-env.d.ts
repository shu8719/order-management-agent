/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** データの入口。fixture (架空データ版、既定) か live (本物版) */
  readonly VITE_DATA_SOURCE?: string;
  /** 架空データ版の利用者の役割。admin / approver (既定) / viewer */
  readonly VITE_FIXTURE_ROLE?: string;
}
