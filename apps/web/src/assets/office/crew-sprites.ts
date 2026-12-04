import layout from './layout.json';

// 島型オフィスの絵 (layout.json と同じ場所の PNG) を、部屋 (office) と確認画面 (order-review) の両方から読む入口。
// ここにあるのは lint の境界のため: shared/ は feature と素材に、feature は他の feature に依存できないので、
// 両方が読めるのは src/assets/ だけになる。

const urls = import.meta.glob<string>('./*.png', { eager: true, import: 'default' });

/** layout.json に書いてある画像の名前から、読み込んだ URL を返す */
export function artUrl(name: string): string {
  const url = urls[`./${name}`];
  if (!url) throw new Error(`office art not found: ${name}`);
  return url;
}

export type CrewId = keyof typeof layout.people;

export interface CrewPortrait {
  readonly src: string;
  readonly width: number;
  readonly height: number;
  /** 顔の窓 (StageProgress、42×36) に頭を入れるための、絵の切り抜きの左上 (px。絵は 3 倍なので 3 の倍数) */
  readonly faceTop: number;
  readonly faceLeft: number;
}

/** 係の正面向きの絵 (1 ドット = 3px の等倍)。カード・確認画面のせりふ・段階の進み具合の顔 */
export const crewPortraits = Object.fromEntries(
  (Object.keys(layout.people) as CrewId[]).map((id) => {
    const { src, width, height, faceTop, faceLeft } = layout.people[id].portrait;
    return [id, { src: artUrl(src), width, height, faceTop, faceLeft }];
  }),
) as Readonly<Record<CrewId, CrewPortrait>>;
