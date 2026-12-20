import anonymousCatArt from './assets/mascot/salttalk-mascot.png';
import failureArt from './assets/mascot/failure.svg';
import successArt from './assets/mascot/success.svg';
import thinkingArt from './assets/mascot/thinking.svg';

export type MascotState = 'default' | 'thinking' | 'success' | 'failure' | 'battle';

export type MascotSize = 'sm' | 'md' | 'lg' | 'xl';

interface MascotProps {
  size?: MascotSize;
  state?: MascotState;
  message?: string;
  className?: string;
}

const MASCOT_ART: Record<MascotState, string> = {
  default: anonymousCatArt,
  thinking: thinkingArt,
  success: successArt,
  failure: failureArt,
  battle: anonymousCatArt,
};

const STATE_BADGE: Record<MascotState, string> = {
  default: '>_',
  thinking: '?',
  success: '★',
  failure: '!',
  battle: '»',
};

const MASCOT_ALT: Record<MascotState, string> = {
  default: 'Кот Анонимус в белой маске и худи за ноутбуком',
  thinking: 'Кот Анонимус задумался над расшифровкой секретного послания',
  success: 'Кот Анонимус радуется победе',
  failure: 'Кот Анонимус забавно реагирует на ошибку',
  battle: 'Кот Анонимус в белой маске готовится к дуэли за ноутбуком',
};

/**
 * Кот Анонимус — главный маскот SaltTalk: Secret Network.
 *
 * Набор состояний лежит в `assets/mascot/`:
 * Основной образ и арена используют новый PNG; особые реакции сохраняют
 * отдельные локальные иллюстрации.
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
          src={MASCOT_ART[state]}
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
