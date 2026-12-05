<script>
  import { onMount } from 'svelte';
  import { appSettingsOpen, songFilesOpen, songSettingsRevision } from '../stores/appStore.js';
  import { getSongOutput, syncSongOutput } from '../services/api.js';
  import SongArtwork from './SongArtwork.svelte';
  import YouTubeSearch from './YouTubeSearch.svelte';

  export let id;
  let output;
  let dialog;
  let includeVideo = true;
  let url = '';
  let gap = 0;
  let saving = false;
  let error = '';

  onMount(() => {
    let running = true;
    let timer;
    async function poll() {
      try {
        const status = await getSongOutput(id);
        if (running) output = status;
      } catch (e) {
        if (running) error = e.message;
      } finally {
        if (running) timer = setTimeout(poll, 1800);
      }
    }
    const unsubscribe = songSettingsRevision.subscribe(() => {
      syncSongOutput(id).then(status => { if (running) output = status; })
        .catch(e => { if (running) error = e.message; });
    });
    poll();
    return () => { running = false; clearTimeout(timer); unsubscribe(); songFilesOpen.set(false); };
  });

  async function show() {
    try {
      output = await getSongOutput(id);
      includeVideo = output.include_video;
      url = output.video_url;
      gap = output.video_gap;
      songFilesOpen.set(true);
      dialog.showModal();
    } catch (e) { error = e.message; }
  }

  async function save() {
    saving = true;
    error = '';
    try {
      output = await syncSongOutput(id, { include_video: includeVideo, video_url: url, video_gap: gap, retry_video: true });
      dialog.close();
    } catch (e) { error = e.message; }
    finally { saving = false; }
  }

  function settings() {
    dialog.close();
    appSettingsOpen.set(true);
  }
</script>

<div class="song-files">
  <button type="button" on:click={show}>Song files</button>
  {#if output?.saving}<span role="status">Saving song…</span>
  {:else if output?.error}<span class="error" role="status">{output.error}</span>
  {:else if output?.path}<span title={output.path}>Song autosaved</span>
  {:else if output}<button type="button" on:click={() => appSettingsOpen.set(true)}>Choose songs folder…</button>{/if}
  {#if error && !$songFilesOpen}<span class="error" role="alert">{error}</span>{/if}
</div>

<dialog bind:this={dialog} on:close={() => songFilesOpen.set(false)} aria-labelledby="song-files-title">
  {#if $songFilesOpen}
    <h2 id="song-files-title">Song files</h2>
    {#if output?.path}<p class="path">{output.path}</p>{/if}
    {#if output?.video_status}<p>{output.video_status}</p>{/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <form on:submit|preventDefault={save}>
      <label class="checkbox"><input type="checkbox" bind:checked={includeVideo} /> Include a music video</label>
      <label>YouTube video link
        <input bind:value={url} disabled={!includeVideo} placeholder="Find a matching music video automatically" />
      </label>
      {#if includeVideo}<YouTubeSearch action="Use video" on:select={(event) => url = event.detail.url} />{/if}
      <label>Video offset (seconds)
        <input type="number" step="0.1" bind:value={gap} disabled={!includeVideo} />
      </label>
      <div class="actions">
        <button type="button" on:click={settings}>Settings</button>
        <button type="button" on:click={() => dialog.close()}>Cancel</button>
        <button disabled={saving}>Save song options</button>
      </div>
    </form>
    <SongArtwork {id} />
  {/if}
</dialog>

<style>
  .song-files { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; font-size: .82rem; }
  .song-files span, .path { color: #b6c4d6; }
  dialog { width: min(32rem, calc(100vw - 3rem)); max-height: 82vh; overflow-y: auto; padding: 1.25rem; border: 1px solid #364153; border-radius: 10px; background: #161b22; color: #e2e8f0; }
  dialog::backdrop { background: #000a; }
  h2 { margin: 0 0 .75rem; }
  p { overflow-wrap: anywhere; }
  form, label { display: grid; gap: .65rem; }
  label.checkbox { display: flex; align-items: center; }
  input:not([type="checkbox"]), button { font: inherit; color: inherit; padding: .4rem .6rem; background: #21262d; border: 1px solid #485565; border-radius: 5px; }
  input:not([type="checkbox"]) { background: #0d1117; }
  button { cursor: pointer; }
  .actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .5rem; }
  .error { color: #ffaba2 !important; }
</style>
