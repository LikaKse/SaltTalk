import { View } from 'react-native';

import { colors } from './theme';

interface MascotProps {
  size?: number;
}

/** Солька — пиксельный маскот SaltTalk, собранный из простых RN-элементов. */
export function Mascot({ size = 44 }: MascotProps) {
  const unit = size / 44;
  const px = (value: number) => Math.max(1, Math.round(value * unit));

  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel="Солька — солонка-хакер, маскот SaltTalk"
      style={{ width: px(44), height: px(50), position: 'relative' }}
    >
      <View
        style={{
          position: 'absolute',
          left: px(20),
          top: 0,
          width: px(4),
          height: px(5),
          backgroundColor: colors.yellow,
        }}
      />
      <View
        style={{
          position: 'absolute',
          left: px(2),
          top: px(18),
          width: px(5),
          height: px(12),
          borderRadius: px(3),
          backgroundColor: colors.lavender,
        }}
      />
      <View
        style={{
          position: 'absolute',
          right: px(2),
          top: px(18),
          width: px(5),
          height: px(12),
          borderRadius: px(3),
          backgroundColor: colors.lavender,
        }}
      />
      <View
        style={{
          position: 'absolute',
          left: px(11),
          top: px(1),
          width: px(22),
          height: px(8),
          borderRadius: px(3),
          backgroundColor: colors.teal,
        }}
      />
      <View
        style={{
          position: 'absolute',
          left: px(15),
          top: px(3),
          width: px(2),
          height: px(2),
          backgroundColor: colors.paper,
        }}
      />
      <View
        style={{
          position: 'absolute',
          left: px(21),
          top: px(2),
          width: px(2),
          height: px(2),
          backgroundColor: colors.paper,
        }}
      />
      <View
        style={{
          position: 'absolute',
          left: px(27),
          top: px(3),
          width: px(2),
          height: px(2),
          backgroundColor: colors.paper,
        }}
      />
      <View
        style={{
          position: 'absolute',
          left: px(4),
          top: px(9),
          width: px(36),
          height: px(38),
          borderRadius: px(12),
          backgroundColor: colors.paper,
          borderWidth: Math.max(1.5, px(1.8)),
          borderColor: colors.ink,
          overflow: 'hidden',
        }}
      >
        <View
          style={{
            position: 'absolute',
            left: px(8),
            top: px(6),
            width: px(4),
            height: px(4),
            backgroundColor: colors.sky,
          }}
        />
        <View
          style={{
            position: 'absolute',
            left: px(15),
            top: px(4),
            width: px(3),
            height: px(3),
            backgroundColor: colors.yellow,
          }}
        />
        <View
          style={{
            position: 'absolute',
            right: px(8),
            top: px(7),
            width: px(4),
            height: px(4),
            backgroundColor: colors.coral,
          }}
        />
        <View
          style={{
            position: 'absolute',
            left: px(8),
            top: px(17),
            width: px(4),
            height: px(5),
            backgroundColor: colors.ink,
          }}
        />
        <View
          style={{
            position: 'absolute',
            right: px(8),
            top: px(17),
            width: px(4),
            height: px(5),
            backgroundColor: colors.ink,
          }}
        />
        <View
          style={{
            position: 'absolute',
            left: px(12),
            top: px(25),
            width: px(5),
            height: px(3),
            backgroundColor: '#FFB199',
          }}
        />
        <View
          style={{
            position: 'absolute',
            right: px(7),
            top: px(25),
            width: px(5),
            height: px(3),
            backgroundColor: '#FFB199',
          }}
        />
        <View
          style={{
            position: 'absolute',
            left: px(16),
            top: px(29),
            width: px(9),
            height: px(5),
            borderBottomWidth: Math.max(1.5, px(1.8)),
            borderLeftWidth: Math.max(1, px(1.3)),
            borderRightWidth: Math.max(1, px(1.3)),
            borderColor: colors.ink,
            borderBottomLeftRadius: px(5),
            borderBottomRightRadius: px(5),
          }}
        />
      </View>
      <View
        style={{
          position: 'absolute',
          left: px(3),
          top: px(21),
          width: px(3),
          height: px(6),
          borderRadius: px(1.5),
          backgroundColor: colors.sky,
        }}
      />
      <View
        style={{
          position: 'absolute',
          right: px(3),
          top: px(21),
          width: px(3),
          height: px(6),
          borderRadius: px(1.5),
          backgroundColor: colors.sky,
        }}
      />
      <View
        style={{
          position: 'absolute',
          left: px(0),
          top: px(34),
          width: px(6),
          height: px(4),
          borderRadius: px(2),
          backgroundColor: colors.sky,
        }}
      />
      <View
        style={{
          position: 'absolute',
          right: px(0),
          top: px(34),
          width: px(6),
          height: px(4),
          borderRadius: px(2),
          backgroundColor: colors.sky,
        }}
      />
    </View>
  );
}
