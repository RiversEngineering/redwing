<script>
  // Live camera feed drawn on a canvas, with an optional colour picker.
  //
  // Used by both the Overview panel (small, `compact`) and the Controller
  // tab (large). In picker mode, clicking the image samples a small patch of
  // pixels at full camera resolution and suggests an HSV range as a
  // ready-to-paste `cam.add_color(...)` line — the same maths as the
  // library's camera.sample_color(), so the two agree.
  import { onMount, createEventDispatcher } from 'svelte';
  import { cameraFrame } from '../lib/stores.js';
  import { copyText } from '../lib/clipboard.js';

  export let pickerMode = false;   // bind: from the parent's PICK button
  export let compact    = false;   // smaller text / less help for the Overview panel

  const dispatch = createEventDispatcher();

  let canvas;
  let wrapper;
  let snippetEl;

  let lastImg  = null;     // last decoded frame (native resolution)
  let imgRect  = null;     // { dx, dy, dw, dh } of the letterboxed image, in CSS px
  let samples  = [];       // [{ hs: [], ss: [], vs: [], rs: [], gs: [], bs: [] }]
  let points   = [];       // [{ x, y }] picked points, in image pixels (for markers)
  let addMode  = false;    // touch-friendly alternative to shift-click
  let copyState = '';      // '' | 'copied' | 'manual'

  const COLOR_NAME = 'my_color';

  // Leaving picker mode clears the sample
  $: if (!pickerMode) clearSample();

  // ── Canvas sizing (crisp on high-DPI screens) ──────────────────────────────

  function syncCanvasSize() {
    if (!canvas || !wrapper) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width  = Math.round(wrapper.clientWidth  * dpr);
    canvas.height = Math.round(wrapper.clientHeight * dpr);
    redraw();
  }

  onMount(() => {
    const ro = new ResizeObserver(syncCanvasSize);
    ro.observe(wrapper);
    syncCanvasSize();
    return () => ro.disconnect();
  });

  // ── Frame rendering ────────────────────────────────────────────────────────

  function decode(b64) {
    if (!b64) return;
    const img = new Image();
    img.onload = () => { lastImg = img; redraw(); };
    img.src = 'data:image/jpeg;base64,' + b64;
  }

  $: decode($cameraFrame);

  function redraw() {
    if (!canvas || !wrapper) return;
    const ctx = canvas.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    const cw = wrapper.clientWidth, ch = wrapper.clientHeight;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cw, ch);
    if (!lastImg) return;

    const scale = Math.min(cw / lastImg.width, ch / lastImg.height);
    const dw = lastImg.width * scale, dh = lastImg.height * scale;
    const dx = (cw - dw) / 2, dy = (ch - dh) / 2;
    ctx.drawImage(lastImg, dx, dy, dw, dh);
    imgRect = { dx, dy, dw, dh };

    // Markers where the user sampled
    for (const p of points) {
      const x = dx + (p.x / lastImg.width)  * dw;
      const y = dy + (p.y / lastImg.height) * dh;
      ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(0,0,0,0.8)';
      ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.stroke();
      ctx.lineWidth = 1.5; ctx.strokeStyle = '#fff';
      ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.stroke();
    }
  }

  // ── Colour maths (OpenCV HSV: H 0–179, S/V 0–255) ──────────────────────────

  function rgbToHsvOcv(r, g, b) {
    const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
    let h = 0;
    if (d !== 0) {
      if      (max === r) h = 60 * (g - b) / d;
      else if (max === g) h = 120 + 60 * (b - r) / d;
      else                h = 240 + 60 * (r - g) / d;
      if (h < 0) h += 360;
    }
    return [Math.round(h / 2) % 180, max === 0 ? 0 : Math.round(255 * d / max), max];
  }

  function percentile(arr, p) {
    const a = [...arr].sort((x, y) => x - y);
    const i = Math.min(a.length - 1, Math.max(0, Math.floor((p / 100) * (a.length - 1))));
    return a[i];
  }

  // Shortest distance between two hues on the 0–179 circle
  function hueDist(a, b) {
    const d = Math.abs(a - b) % 180;
    return Math.min(d, 180 - d);
  }

  function summarise(samples) {
    const hs = samples.flatMap(s => s.hs);
    const ss = samples.flatMap(s => s.ss);
    const vs = samples.flatMap(s => s.vs);
    if (!hs.length) return null;

    // Hue is an angle, so average it on the circle (reds near 0 and 179
    // would otherwise average to green).
    let sx = 0, sy = 0;
    for (const h of hs) { const a = h * Math.PI / 90; sx += Math.cos(a); sy += Math.sin(a); }
    const h = (Math.round(Math.atan2(sy, sx) * 90 / Math.PI) + 180) % 180;
    const s = percentile(ss, 50);
    const v = percentile(vs, 50);

    // Hue window: ±12 by default, wider if the samples spread further
    // (e.g. several clicks under different lighting).
    const spread = percentile(hs.map(x => hueDist(x, h)), 95);
    const hw = Math.min(45, Math.max(12, spread + 4));
    const lower = [(h - hw + 180) % 180,
                   Math.max(40, percentile(ss, 10) - 40),
                   Math.max(40, percentile(vs, 10) - 60)];
    const upper = [(h + hw) % 180, 255, 255];

    const avg = k => Math.round(samples.flatMap(x => x[k]).reduce((a, b) => a + b, 0) /
                                samples.reduce((n, x) => n + x[k].length, 0));
    const hex = '#' + [avg('rs'), avg('gs'), avg('bs')]
      .map(c => c.toString(16).padStart(2, '0')).join('');

    return { h, s, v, lower, upper, hex, reliable: s >= 60 && v >= 50 };
  }

  $: result  = summarise(samples);
  $: snippet = result
    ? `cam.add_color("${COLOR_NAME}", (${result.lower.join(', ')}), (${result.upper.join(', ')}))`
    : '';

  // ── Clicking ───────────────────────────────────────────────────────────────

  function handleClick(e) {
    if (!pickerMode) { dispatch('plainclick'); return; }
    if (!lastImg || !imgRect) return;

    // Click position → image pixel; ignore the black letterbox bars
    const rect = canvas.getBoundingClientRect();
    const cx = e.clientX - rect.left, cy = e.clientY - rect.top;
    const { dx, dy, dw, dh } = imgRect;
    if (cx < dx || cx > dx + dw || cy < dy || cy > dy + dh) return;
    const ix = Math.floor((cx - dx) / dw * lastImg.width);
    const iy = Math.floor((cy - dy) / dh * lastImg.height);

    // Sample a small patch at full resolution (≈5 px at 640 wide) — one pixel
    // is too noisy with JPEG compression.
    const half = Math.max(1, Math.round(2 * lastImg.width / 640));
    const x0 = Math.max(0, ix - half), y0 = Math.max(0, iy - half);
    const w  = Math.min(lastImg.width  - x0, half * 2 + 1);
    const h  = Math.min(lastImg.height - y0, half * 2 + 1);
    const off = document.createElement('canvas');
    off.width = w; off.height = h;
    const octx = off.getContext('2d', { willReadFrequently: true });
    octx.drawImage(lastImg, x0, y0, w, h, 0, 0, w, h);
    const data = octx.getImageData(0, 0, w, h).data;

    const sample = { hs: [], ss: [], vs: [], rs: [], gs: [], bs: [] };
    for (let i = 0; i < data.length; i += 4) {
      const [r, g, b] = [data[i], data[i + 1], data[i + 2]];
      const [hh, ss, vv] = rgbToHsvOcv(r, g, b);
      sample.hs.push(hh); sample.ss.push(ss); sample.vs.push(vv);
      sample.rs.push(r);  sample.gs.push(g);  sample.bs.push(b);
    }

    if ((e.shiftKey || addMode) && samples.length) {
      samples = [...samples, sample];
      points  = [...points, { x: ix, y: iy }];
    } else {
      samples = [sample];
      points  = [{ x: ix, y: iy }];
    }
    copyState = '';
    redraw();
  }

  function clearSample() {
    samples = [];
    points = [];
    addMode = false;
    copyState = '';
    redraw();
  }

  async function copySnippet() {
    if (await copyText(snippet)) {
      copyState = 'copied';
      setTimeout(() => { if (copyState === 'copied') copyState = ''; }, 2000);
    } else {
      // Couldn't copy — select the text so Ctrl/Cmd+C works
      copyState = 'manual';
      selectSnippet();
    }
  }

  function selectSnippet() {
    if (!snippetEl) return;
    const range = document.createRange();
    range.selectNodeContents(snippetEl);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }
</script>

<div class="relative w-full h-full bg-black overflow-hidden" bind:this={wrapper}>
  <canvas
    bind:this={canvas}
    class="absolute inset-0 w-full h-full block {pickerMode ? 'cursor-crosshair' : 'cursor-pointer'}"
    on:click={handleClick}
  />

  {#if pickerMode && !result}
    <!-- Hint -->
    <div class="absolute inset-x-0 bottom-2 flex justify-center pointer-events-none px-2">
      <div class="bg-black/75 text-amber-300 font-mono rounded-full text-center
                  {compact ? 'text-[10px] px-2.5 py-0.5' : 'text-xs px-3 py-1'}">
        Click the object to sample its colour
      </div>
    </div>
  {/if}

  {#if pickerMode && result}
    <!-- Result bar, docked to the bottom so it always fits in the panel -->
    <div class="absolute inset-x-0 bottom-0 bg-[#0f1219]/90 border-t border-[#3a4258]
                {compact ? 'p-1.5 space-y-1' : 'p-2.5 space-y-1.5'}">
      <div class="flex items-center gap-2 min-w-0">
        <div class="rounded border border-white/20 flex-shrink-0 {compact ? 'w-5 h-5' : 'w-7 h-7'}"
             style="background: {result.hex}" />
        <div class="font-mono text-slate-300 whitespace-nowrap {compact ? 'text-[10px]' : 'text-xs'}">
          H{result.h} S{result.s} V{result.v}
        </div>
        {#if samples.length > 1}
          <div class="font-mono text-slate-500 whitespace-nowrap {compact ? 'text-[10px]' : 'text-xs'}">
            · {samples.length} samples
          </div>
        {/if}
        {#if !result.reliable}
          <div class="font-mono text-amber-400 truncate {compact ? 'text-[10px]' : 'text-xs'}"
               title="Low saturation or brightness — pale, grey, white or black things are hard to track by colour">
            too pale/dark
          </div>
        {/if}

        <div class="ml-auto flex items-center gap-1 flex-shrink-0">
          <button
            on:click={() => (addMode = !addMode)}
            class="font-mono rounded border transition-colors
                   {compact ? 'text-[10px] px-1.5 py-0.5' : 'text-xs px-2 py-1'}
                   {addMode
                     ? 'bg-amber-500/20 text-amber-300 border-amber-500/40'
                     : 'text-slate-400 border-[#3a4258] hover:text-slate-200'}"
            title="Click more spots (e.g. the lit and shaded sides) to widen the range. Shift-click does the same."
          >+ Add</button>
          <button
            on:click={copySnippet}
            class="font-mono rounded border transition-colors
                   {compact ? 'text-[10px] px-1.5 py-0.5' : 'text-xs px-2 py-1'}
                   {copyState === 'copied'
                     ? 'bg-emerald-600/30 text-emerald-300 border-emerald-600/40'
                     : 'bg-[#1e2230] text-slate-200 border-[#3a4258] hover:bg-[#262b3d]'}"
          >{copyState === 'copied' ? '✓ Copied' : 'Copy'}</button>
          <button
            on:click={clearSample}
            class="text-slate-500 hover:text-slate-200 leading-none px-1 {compact ? 'text-xs' : 'text-sm'}"
            title="Clear sample"
          >✕</button>
        </div>
      </div>

      <!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
      <div
        bind:this={snippetEl}
        on:click={selectSnippet}
        class="font-mono text-emerald-300 bg-black/60 rounded whitespace-nowrap overflow-x-auto select-all
               {compact ? 'text-[10px] px-1.5 py-0.5' : 'text-xs px-2 py-1'}"
      >{snippet}</div>

      {#if copyState === 'manual'}
        <div class="font-mono text-amber-300 {compact ? 'text-[10px]' : 'text-xs'}">
          Couldn't copy automatically — the line is selected, press Ctrl+C (⌘C on Mac).
        </div>
      {:else if !compact}
        <div class="text-[11px] text-slate-500">
          Paste after <span class="font-mono">robot.start()</span>, then use
          <span class="font-mono">cam.find_blob("{COLOR_NAME}")</span>.
          Shift-click or <span class="font-mono">+ Add</span> to sample more spots.
        </div>
      {/if}
    </div>
  {/if}
</div>
