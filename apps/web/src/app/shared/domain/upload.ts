import type { components } from '../contract/api';

/** サーバーがアップロードを断る理由 (UploadErrorResponse.code)。 */
export type UploadRejectCode = components['schemas']['UploadErrorResponse']['code'];

/** 1 ファイルの上限 (20MB)。正本はサーバー。 */
export const maxUploadBytes = 20 * 1024 * 1024;

const acceptedTypes = ['application/pdf', 'image/png', 'image/jpeg', 'image/tiff'];
const acceptedExtensions = ['pdf', 'png', 'jpg', 'jpeg', 'tif', 'tiff'];

/** <input type="file"> の accept に渡す値。 */
export const uploadAccept = [...acceptedTypes, ...acceptedExtensions.map((ext) => `.${ext}`)].join(
  ',',
);

function extensionOf(name: string): string {
  return name.split('.').pop()?.toLowerCase() ?? '';
}

/**
 * 送る前の確認 (種類と大きさ)。使い勝手のためだけで、正本はサーバー。
 * 30 ページの上限など、ほかの理由はサーバーが判定する。送ってよければ null。
 */
export function checkUploadFile(file: {
  readonly name: string;
  readonly type: string;
  readonly size: number;
}): UploadRejectCode | null {
  const typeOk =
    acceptedTypes.includes(file.type) || acceptedExtensions.includes(extensionOf(file.name));
  if (!typeOk) return 'unsupported_type';
  if (file.size === 0) return 'empty';
  return file.size > maxUploadBytes ? 'too_large' : null;
}
