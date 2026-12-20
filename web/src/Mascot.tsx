import anonymousCatArt from './assets/mascot/salttalk-mascot.png';

export type MascotState = 'default' | 'thinking' | 'success' | 'failure' | 'battle';

export type MascotSize = 'sm' | 'md' | 'lg' | 'xl';

interface MascotProps {
  size?: MascotSize;
  state?: MascotState;
  message?: string;
  className?: string;
}

const STATE_BADGE: Record<MascotState, string> = {
  default: '>_',
  thinking: '?',
  success: '★',
  failure: '!',
  battle: '»',
};

const MASCOT_ALT: Record<MascotState, string> = {
  default: 'Кот Анонимус в белой маске и худи за ноутбуком',
  thinking: 'Кот Анонимус в белой маске: обдумывание ответа',
  success: 'Кот Анонимус в белой маске: победа',
  failure: 'Кот Анонимус в белой маске: ошибка',
  battle: 'Кот Анонимус в белой маске готовится к дуэли за ноутбуком',
};

/**
 * Кот Анонимус — главный маскот SaltTalk: Secret Network.
 *
 * Во всех состояниях сохраняем один образ. Реакции передают значки и анимация.
 */
export function Mascot({
  size = 'md',
  state = 'default',
  message,
  className,
}: MascotProps) {
  const classes = ['mascot', `mascot-${size}`, `mascot-state-${state}`, className]
    .filter(Boolean)
    .join(' ');

  return (
    <div className={classes} data-state={state}>
      <div className="mascot-stage">
        <img
          className="mascot-image"
          src={anonymousCatArt}
          alt={MASCOT_ALT[state]}
          draggable={false}
        />
        <span className="mascot-badge" aria-hidden="true">
          {STATE_BADGE[state]}
        </span>
        <span className="mascot-sparks" aria-hidden="true">
          <i />
          <i />
          <i />
          <i />
        </span>
      </div>
      {message && <p className="mascot-message">{message}</p>}
    </div>
  );
}
