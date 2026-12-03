import { checkUploadFile, maxUploadBytes } from './upload';

describe('checkUploadFile (送る前の確認。正本はサーバー)', () => {
  it.each([
    ['order.pdf', 'application/pdf'],
    ['scan.png', 'image/png'],
    ['scan.jpg', 'image/jpeg'],
    ['scan.jpeg', 'image/jpeg'],
    ['scan.tif', 'image/tiff'],
    ['scan.tiff', 'image/tiff'],
  ])('%s (%s) は送ってよい', (name, type) => {
    expect(checkUploadFile({ name, type, size: 1000 })).toBeNull();
  });

  it('MIME の種類が空でも、拡張子が PDF・PNG・JPEG・TIFF なら送ってよい', () => {
    expect(checkUploadFile({ name: 'ORDER.PDF', type: '', size: 1000 })).toBeNull();
  });

  it.each([
    ['order.docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
    ['order.xlsx', ''],
    ['photo.gif', 'image/gif'],
  ])('%s は unsupported_type', (name, type) => {
    expect(checkUploadFile({ name, type, size: 1000 })).toBe('unsupported_type');
  });

  it('20MB ちょうどは送ってよく、それを 1 バイトでも超えたら too_large', () => {
    expect(
      checkUploadFile({ name: 'a.pdf', type: 'application/pdf', size: maxUploadBytes }),
    ).toBeNull();
    expect(
      checkUploadFile({ name: 'a.pdf', type: 'application/pdf', size: maxUploadBytes + 1 }),
    ).toBe('too_large');
  });

  it('空のファイルは empty', () => {
    expect(checkUploadFile({ name: 'a.pdf', type: 'application/pdf', size: 0 })).toBe('empty');
  });
});
