<script>
  import { createEventDispatcher } from 'svelte';
  import YouTubeSearch from './YouTubeSearch.svelte';

  export let disabled = false;
  export let action = 'Download';
  export let link = '';
  const dispatch = createEventDispatcher();

  function choose({ url, song }) {
    if (disabled || !url.trim()) return;
    link = url.trim();
    dispatch('select', { url: link, song });
  }
</script>

<div class="youtube-import">
  <p>or from YouTube</p>
  <div class="youtube-row">
    <input type="url" bind:value={link} placeholder="https://www.youtube.com/watch?v=…"
           aria-label="YouTube link" {disabled} on:keydown={(e) => {
             if (e.key === 'Enter') choose({ url: link });
           }} />
    <button type="button" disabled={disabled || !link.trim()} on:click={() => choose({ url: link })}>{action}</button>
  </div>
  <YouTubeSearch {disabled} {action} on:select={(e) => choose(e.detail)} />
  <small>Audio only. Only download songs you have the right to use.</small>
</div>

<style>
  .youtube-import { display: flex; flex-direction: column; gap: .4rem; margin-top: .75rem; }
  p, small { margin: 0; color: #a7b3c2; }
  p { font-size: .85rem; }
  small { font-size: .72rem; }
  .youtube-row { display: flex; gap: .4rem; }
  input, button { font: inherit; font-size: .85rem; border-radius: 6px; padding: .4rem .6rem; }
  input { flex: 1; min-width: 0; background: #11111d; color: #e0e0e0; border: 1px solid #444; }
  button { color: #8bd6ff; background: #1a263a; border: 1px solid #34516e; cursor: pointer; }
  button:disabled { opacity: .5; cursor: default; }
</style>
