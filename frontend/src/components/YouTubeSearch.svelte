<script>
  import { createEventDispatcher, onDestroy } from 'svelte';
  import { searchYouTube } from '../services/api.js';

  export let disabled = false;
  export let action = 'Download';
  const dispatch = createEventDispatcher();
  let query = '';
  let results = null;
  let error = '';
  let pending = null;

  onDestroy(() => pending?.abort());

  function durationLabel(seconds) {
    if (!Number.isFinite(seconds)) return '';
    return Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0');
  }

  async function search() {
    if (pending || disabled || !query.trim()) return;
    const request = new AbortController();
    pending = request;
    results = null;
    error = '';
    try {
      const response = await searchYouTube(query.trim(), request.signal);
      results = response.results;
    } catch (e) {
      if (!request.signal.aborted) error = e.message;
    } finally {
      pending = null;
    }
  }
</script>

<details>
  <summary>Search YouTube</summary>
  <form on:submit|preventDefault={search}>
    <input type="search" bind:value={query} maxlength="200" placeholder="Artist or song title"
           aria-label="Artist or song title on YouTube" disabled={disabled || !!pending}
           on:input={() => { results = null; error = ''; }} />
    <button disabled={disabled || !!pending || !query.trim()}>Search</button>
  </form>
  {#if pending}
    <p role="status">Searching YouTube… The first search may take a minute to set up.</p>
  {:else if error}
    <p role="alert">{error}</p>
  {:else if results && !results.length}
    <p role="status">No videos found. Try another artist or title.</p>
  {:else if results}
    <ul aria-label="YouTube search results">
      {#each results as video}
        <li>
          <div>
            <strong>{video.title}</strong>
            <small>{[video.channel, durationLabel(video.duration)].filter(Boolean).join(' · ')}</small>
          </div>
          <button type="button" {disabled} aria-label={action + ' ' + video.title}
                  on:click={() => dispatch('select', video.url)}>{action}</button>
        </li>
      {/each}
    </ul>
  {/if}
</details>

<style>
  details { width: 100%; color: #b7c1ce; font-size: 0.85rem; text-align: left; }
  summary { color: #4fc3f7; cursor: pointer; }
  form, li { display: flex; align-items: center; gap: 0.5rem; }
  form { margin-top: 0.5rem; }
  input { flex: 1; min-width: 0; padding: 0.4rem; background: #11111d; color: #eee; border: 1px solid #444;
          border-radius: 5px; font: inherit; }
  button { padding: 0.35rem 0.6rem; color: #8bd6ff; background: #1a263a; border: 1px solid #34516e;
           border-radius: 5px; cursor: pointer; font: inherit; }
  button:disabled { opacity: 0.5; cursor: default; }
  p { margin: 0.5rem 0 0; }
  p[role="alert"] { color: #ff9a94; }
  ul { max-height: 16rem; overflow-y: auto; margin: 0.5rem 0 0; padding: 0; list-style: none; }
  li { justify-content: space-between; padding: 0.5rem 0; border-top: 1px solid #30363d; }
  li div { min-width: 0; overflow-wrap: anywhere; }
  small { display: block; color: #a4afbc; }
</style>
