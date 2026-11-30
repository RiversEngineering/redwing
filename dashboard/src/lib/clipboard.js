// Copy text to the clipboard. Returns true if it worked.
//
// navigator.clipboard only exists in a "secure context" — HTTPS or
// localhost. The dashboard is normally opened as http://<robot-ip>, where
// it's undefined, so fall back to the older execCommand('copy') on a
// temporary textarea, which browsers still allow on plain HTTP as long as
// it runs inside a click handler.
export async function copyText(text) {
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Permission denied etc. — try the fallback below.
    }
  }

  const ta = document.createElement('textarea');
  ta.value = text;
  ta.setAttribute('readonly', '');
  // Off-screen but still selectable (display:none can't be selected)
  ta.style.position = 'fixed';
  ta.style.top = '-1000px';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  ta.setSelectionRange(0, text.length);   // iOS Safari ignores select()
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  document.body.removeChild(ta);
  return ok;
}
