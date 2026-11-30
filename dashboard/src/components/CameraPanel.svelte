<script>
  import { connected, cameraFrame, activeTab } from '../lib/stores.js';
  import CameraFeed from './CameraFeed.svelte';

  let pickerMode = false;
</script>

<div class="flex flex-col h-full bg-[#1e2129] rounded-lg border border-[#2e3340] overflow-hidden">

  <!-- Header ---------------------------------------------------------------->
  <div class="flex items-center gap-2 px-3 py-2 border-b border-[#2e3340] flex-shrink-0">
    <!-- camera icon -->
    <svg class="w-4 h-4 text-slate-400 flex-shrink-0" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
      <rect x="1" y="3" width="14" height="10" rx="1.5" stroke="currentColor" stroke-width="1.2"/>
      <circle cx="8" cy="8" r="2.5" stroke="currentColor" stroke-width="1.2"/>
      <circle cx="12.5" cy="5" r="1" fill="currentColor"/>
    </svg>
    <span class="text-xs font-semibold uppercase tracking-widest text-slate-400">Camera</span>

    <div class="ml-auto flex items-center gap-2">
      {#if $connected && $cameraFrame}
        <span class="text-[10px] text-emerald-400 font-mono">LIVE</span>
      {/if}

      <!-- Colour picker toggle -->
      <button
        on:click={() => (pickerMode = !pickerMode)}
        class="flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-mono transition-colors
               {pickerMode
                 ? 'bg-amber-500/20 text-amber-400 border border-amber-500/40'
                 : 'text-slate-500 border border-transparent hover:text-slate-300 hover:border-slate-600'}"
        title="Sample a colour from the frame for HSV colour tracking"
      >
        <!-- pipette / eyedropper icon -->
        <svg class="w-3 h-3" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
          <path d="M11 2l3 3-7 7-1.5 0.5L6 11l0.5-1.5L11 2z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
          <path d="M3 13l2-2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
          <path d="M9.5 3.5l3 3" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
        </svg>
        PICK
      </button>
    </div>
  </div>

  <!-- Video area ------------------------------------------------------------->
  <div class="relative flex-1 bg-black overflow-hidden min-h-0">

    {#if $connected && $cameraFrame}

      <!-- Outside picker mode, clicking the feed opens the Controller tab -->
      <CameraFeed
        bind:pickerMode
        compact
        on:plainclick={() => ($activeTab = 'controller')}
      />

    {:else}
      <!-- svelte-ignore a11y-no-static-element-interactions -->
      <!-- No signal placeholder -->
      <div
        class="flex flex-col items-center justify-center h-full gap-3 text-slate-600 cursor-pointer hover:text-slate-500 transition-colors"
        role="button"
        tabindex="0"
        title="Open Controller tab"
        on:click={() => $activeTab = 'controller'}
        on:keydown={(e) => e.key === 'Enter' && ($activeTab = 'controller')}
      >
        <svg class="w-12 h-12" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="2" y="4" width="20" height="15" rx="2" stroke="currentColor" stroke-width="1.5"/>
          <path d="M8 19v2M16 19v2M5 21h14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
          <line x1="3" y1="3" x2="21" y2="21" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
        </svg>
        <span class="text-sm font-medium">
          {$connected ? 'No camera signal' : 'Waiting for connection…'}
        </span>
      </div>
    {/if}

  </div>
</div>
