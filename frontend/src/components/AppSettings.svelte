<script>
  import { createEventDispatcher, onMount } from 'svelte';
  import { open } from '@tauri-apps/plugin-dialog';
  import { getSongSettings, inTauriApp, saveSongSettings } from '../services/api.js';
  import { songSettingsRevision } from '../stores/appStore.js';

  const dispatch = createEventDispatcher();
  let dialog;
  let settings = null;
  let error = '';
  let saving = false;

  onMount(async () => {
    dialog.showModal();
    try { settings = await getSongSettings(); }
    catch (e) { error = e.message; }
  });

  async function chooseFolder() {
    try {
      const path = await open({ directory: true, title: 'Choose your songs folder', defaultPath: settings.folder || undefined });
      if (path) settings.folder = path;
    } catch (e) { error = e.message; }
  }

  async function save() {
    saving = true;
    error = '';
    try {
      await saveSongSettings(settings);
      songSettingsRevision.update(revision => revision + 1);
      dialog.close();
    } catch (e) { error = e.message; }
    finally { saving = false; }
  }
</script>

<dialog bind:this={dialog} on:close={() => dispatch('close')} aria-labelledby="app-settings-title">
  <h2 id="app-settings-title">Settings</h2>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if settings}
    <form on:submit|preventDefault={save}>
      <label>Songs folder <input bind:value={settings.folder} readonly={inTauriApp} placeholder="Choose a folder for autosaved songs" /></label>
      {#if inTauriApp}<button type="button" on:click={chooseFolder}>Choose folder…</button>{/if}
      <label>Preferred video quality
        <select bind:value={settings.video_height}>
          <option value={360}>360p</option>
          <option value={480}>480p</option>
          <option value={720}>720p</option>
          <option value={1080}>1080p</option>
        </select>
      </label>
      <label>Audio format
        <select bind:value={settings.audio_format}>
          <option value="mp3">MP3</option>
          <option value="ogg">Ogg Vorbis</option>
        </select>
      </label>
      <div class="actions">
        <button type="button" on:click={() => dialog.close()}>Cancel</button>
        <button disabled={saving}>Save settings</button>
      </div>
    </form>
  {:else}
    <button on:click={() => dialog.close()}>Close</button>
  {/if}
</dialog>

<style>
  dialog { width: min(28rem, calc(100vw - 3rem)); padding: 1.25rem; border: 1px solid #364153; border-radius: 10px; background: #161b22; color: #e2e8f0; }
  dialog::backdrop { background: #000a; }
  h2 { margin: 0 0 1rem; }
  form, label { display: grid; gap: .55rem; }
  input, select, button { font: inherit; color: inherit; padding: .45rem .65rem; background: #21262d; border: 1px solid #485565; border-radius: 5px; }
  input, select { background: #0d1117; }
  button { cursor: pointer; }
  .actions { display: flex; justify-content: flex-end; gap: .5rem; margin-top: .5rem; }
  p { color: #ffaba2; }
</style>
