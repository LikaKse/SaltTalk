import { Image } from 'react-native';
import type { ImageSourcePropType } from 'react-native';

export type MascotState = 'default' | 'thinking' | 'success' | 'failure' | 'battle';

interface MascotProps {
  size?: number;
  state?: MascotState;
}

const MASCOT_ART: Record<MascotState, ImageSourcePropType> = {
  default: require('../assets/mascot/default.png'),
  thinking: require('../assets/mascot/thinking.png'),
  success: require('../assets/mascot/success.png'),
  failure: require('../assets/mascot/failure.png'),
  battle: require('../assets/mascot/battle.png'),
};

const MASCOT_LABEL: Record<MascotState, string> = {
  default: 'Кот Анонимус приветствует нового агента',
  thinking: 'Кот Анонимус думает над расшифровкой',
  success: 'Кот Анонимус радуется победе',
  failure: 'Кот Анонимус забавно реагирует на ошибку',
  battle: 'Кот Анонимус в боевом настрое перед дуэлью',
};

/**
 * Кот Анонимус — главный маскот SaltTalk: Secret Network.
 * Локальные прозрачные PNG-ассеты лежат в `mobile/assets/mascot/`.
 */
export function Mascot({ size = 44, state = 'default' }: MascotProps) {
  return (
    <Image
      accessible
      accessibilityRole="image"
      accessibilityLabel={MASCOT_LABEL[state]}
      source={MASCOT_ART[state]}
      resizeMode="contain"
      style={{ width: size, height: size }}
    />
  );
}
