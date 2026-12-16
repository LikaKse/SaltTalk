/**
 * Копирование текста в буфер обмена с запасным вариантом для браузеров,
 * где Clipboard API недоступен или запрещён (например, небезопасный контекст).
 */
export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) {
    return false;
  }

  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Переходим к запасному способу ниже.
    }
  }

  if (typeof document === 'undefined') {
    return false;
  }

  const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const helper = document.createElement('textarea');
  helper.value = text;
  helper.setAttribute('readonly', '');
  helper.setAttribute('aria-hidden', 'true');
  helper.style.position = 'fixed';
  helper.style.top = '0';
  helper.style.left = '-9999px';
  helper.style.opacity = '0';

  document.body.appendChild(helper);
  let succeeded = false;
  try {
    helper.focus();
    helper.select();
    helper.setSelectionRange(0, helper.value.length);
    succeeded = document.execCommand('copy');
  } catch {
    succeeded = false;
  } finally {
    helper.remove();
    previousFocus?.focus();
  }
  return succeeded;
}
