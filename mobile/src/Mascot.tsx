import { Image } from 'react-native';
import type { ImageSourcePropType } from 'react-native';

export type MascotState = 'default' | 'thinking' | 'success' | 'failure' | 'battle';

interface MascotProps {
  size?: number;
  state?: MascotState;
}

const ANONYMOUS_CAT_ART: ImageSourcePropType = require('../assets/mascot/salttalk-mascot.png');

const MASCOT_LABEL: Record<MascotState, string> = {
  default: 'Кот Анонимус в белой маске и худи за ноутбуком',
  thinking: 'Кот Анонимус в белой маске: обдумывание ответа',
  success: 'Кот Анонимус в белой маске: победа',
  failure: 'Кот Анонимус в белой маске: ошибка',
  battle: 'Кот Анонимус в белой маске готовится к дуэли за ноутбуком',
};

/**
 * Кот Анонимус — главный маскот SaltTalk: Secret Network.
 * Единый локальный PNG для всех экранов и состояний.
 */
export function Mascot({ size = 44, state = 'default' }: MascotProps) {
  return (
    <Image
      accessible
      accessibilityRole="image"
      accessibilityLabel={MASCOT_LABEL[state]}
      source={ANONYMOUS_CAT_ART}
      resizeMode="contain"
      style={{ width: size, height: size }}
    />
  );
}
