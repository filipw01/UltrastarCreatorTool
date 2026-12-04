<script>
  import { createEventDispatcher, onMount } from 'svelte';
  import { open as chooseDirectory } from '@tauri-apps/plugin-dialog';
  import { inTauriApp, listLibraryCharts, openLibraryChart } from '../services/api.js';

  const dispatch = createEventDispatcher();
  const storageKey = 'songLibraryFolder';
  let folder = '';
  let typedFolder = '';
  let songs = [];
  let query = '';
  let busy = false;
  let opening = '';
  let error = '';
  let limit = 100;
  let active = true;
  $: terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  $: matches = songs.filter(song => {
    const text = `${song.artist} ${song.title} ${song.chart}`.toLowerCase();
    return terms.every(term => text.includes(term));
  });

  onMount(() => {
    const saved = localStorage.getItem(storageKey);
    if (saved) {
      folder = typedFolder = saved;
      scan(saved);
    }
    return () => { active = false; };
  });

  async function scan(path) {
    if (busy || !path.trim()) return;
    busy = true;
    error = '';
    try {
      const result = await listLibraryCharts(path);
      folder = typedFolder = path;
      songs = result.charts;
      query = '';
      limit = 100;
      localStorage.setItem(storageKey, path);
    } catch (e) {
      error = e.message;
    } finally {
      busy = false;
    }
  }

  async function choose() {
    try {
      const path = await chooseDirectory({ directory: true, title: 'Choose your UltraStar songs folder',
                                           defaultPath: folder || undefined });
      if (path) await scan(path);
    } catch (e) {
      error = e.message || String(e);
    }
  }

  async function open(song) {
    if (opening || busy) return;
    opening = song.chart;
    error = '';
    try {
      const session = await openLibraryChart(folder, song.chart);
      if (active) dispatch('open', session);
    } catch (e) {
      error = e.message;
    } finally {
      opening = '';
    }
  }
</script>

<section class="library" aria-label="Song library">
  <h2>Song library</h2>
  {#if inTauriApp}
    <div class="controls">
      <button on:click={choose} disabled={busy || !!opening}>{folder ? 'Change folder' : 'Choose songs folder'}</button>
      {#if folder}
        <button on:click={() => scan(folder)} disabled={busy || !!opening}>Refresh</button>
        <span class="path">{folder}</span>
      {/if}
    </div>
  {:else}
    <form class="controls" on:submit|preventDefault={() => scan(typedFolder.trim())}>
      <input type="text" bind:value={typedFolder} aria-label="Songs folder path" placeholder="Full path to your songs folder" />
      <button disabled={busy || !!opening || !typedFolder.trim()}>Scan folder</button>
    </form>
  {/if}

  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if busy}
    <p role="status">Finding charts…</p>
  {:else if songs.length}
    <input type="search" bind:value={query} on:input={() => limit = 100}
      aria-label="Search song library" placeholder="Search by artist, title or filename" />
    {#if matches.length}
      <ul>
        {#each matches.slice(0, limit) as song (song.chart)}
          <li><button class="song" on:click={() => open(song)} disabled={!!opening}>
            <strong>{song.artist ? song.artist + ' — ' : ''}{song.title}</strong>
            <span>{opening === song.chart ? 'Opening in editor…' : song.chart}</span>
          </button></li>
        {/each}
      </ul>
      {#if limit < matches.length}
        <button on:click={() => limit += 100}>Show more ({matches.length - limit} remaining)</button>
      {/if}
    {:else}
      <p>No matching songs.</p>
    {/if}
  {:else if folder && !error}
    <p>No UltraStar charts found in this folder.</p>
  {/if}
</section>

<style>
  .library { margin: 1.5rem 0; }
  h2 { font-size: 1.15rem; color: #cbd5e1; }
  .controls { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; margin-bottom: .65rem; }
  input { box-sizing: border-box; padding: .55rem; background: #0f172a; border: 1px solid #334155; border-radius: 6px; color: #e2e8f0; }
  input[type="text"] { flex: 1; min-width: 12rem; }
  input[type="search"] { width: 100%; }
  button { background: #1e293b; border: 1px solid #334155; color: #cbd5e1; border-radius: 6px; padding: .45rem .7rem; cursor: pointer; }
  button:hover:not(:disabled) { border-color: #4fc3f7; }
  button:disabled { opacity: .65; cursor: wait; }
  .path, .song span, p { color: #94a3b8; font-size: .85rem; overflow-wrap: anywhere; }
  .error { color: #fca5a5; }
  ul { list-style: none; max-height: 18rem; overflow-y: auto; padding: 0; margin: .5rem 0; }
  .song { display: grid; width: 100%; text-align: left; gap: .15rem; margin-bottom: .2rem; }
</style>
