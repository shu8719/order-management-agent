// LazyMotion が後から読む Motion の機能。layout アニメーションを含む domMax を使う
// (今の紙の移動は animate の x / y なので domAnimation でも足りる。将来の layout 系の動きのために domMax を保つ)。
export { domMax as motionFeatures } from 'motion/react';
