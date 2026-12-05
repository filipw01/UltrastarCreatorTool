<script>
  import { createEventDispatcher, onDestroy, onMount } from 'svelte';
  import { SUPPORTED_LANGUAGES } from '../lib/languages.ts';
  import { deleteSession, downloadYouTubeAudio, getProcessingQueue, queueDownloadedSong, queueSong } from '../services/api.js';
  import SongNameModal from './SongNameModal.svelte';
  import TransferModal from './TransferModal.svelte';
  import YouTubeAudioPicker from './YouTubeAudioPicker.svelte';

  export let openSession;
  const dispatch = createEventDispatcher();
  const states = {
    waiting: 'Waiting', separating: 'Separating vocals', lyrics: 'Finding lyrics',
    generating: 'Generating chart', ready: 'Ready to review', failed: 'Needs attention',
  };
  const steps = { tempo: 'Finding tempo', pitch: 'Finding pitches', align: 'Aligning lyrics', notes: 'Building notes', write: 'Writing chart' };
  let filesInput;
  let language = 'en';
  let uploading = '';
  let uploadErrors = [];
  let connectionError = '';
  let items = [];
  let link = '';
  let transfer = null;
  let downloaded = null;
  let youtubeMessage = '';
  let youtubeError = '';
  $: addingSong = !!uploading || !!transfer || !!downloaded;

  onDestroy(() => transfer?.abort.abort());

  onMount(() => {
    let mounted = true;
    let timer;
    let previousStates = '';
    async function poll() {
      try {
        const data = await getProcessingQueue();
        if (!mounted) return;
        items = data.items;
        connectionError = '';
        const states = items.map(item => `${item.id}:${item.state}`).join(',');
        if (states !== previousStates) dispatch('change');
        previousStates = states;
      } catch (error) {
        if (mounted) connectionError = error.message;
      } finally {
        if (mounted) timer = setTimeout(poll, 2000);
      }
    }
    poll();
    return () => { mounted = false; clearTimeout(timer); };
  });

  async function addFiles(event) {
    const files = Array.from(event.currentTarget.files);
    event.currentTarget.value = '';
    const batchLanguage = language;
    uploadErrors = [];
    for (const [index, file] of files.entries()) {
      uploading = `Adding ${index + 1} of ${files.length} · ${file.name}`;
      try {
        await queueSong(file, batchLanguage);
      } catch (error) {
        uploadErrors = [...uploadErrors, `${file.name} — ${error.message}`];
      }
    }
    uploading = '';
    dispatch('change');
  }

  async function addYouTube(event) {
    if (addingSong) return;
    const abort = new AbortController();
    transfer = { abort, status: 'Getting the video…', percent: null };
    youtubeMessage = youtubeError = '';
    try {
      downloaded = await downloadYouTubeAudio(event.detail, '', abort.signal, (status, percent) => {
        transfer = { abort, status, percent };
      });
    } catch (error) {
      if (!abort.signal.aborted) youtubeError = error.message;
    } finally {
      transfer = null;
    }
  }

  async function discardDownloaded() {
    const id = downloaded.session_id;
    downloaded = null;
    try {
      await deleteSession(id);
      dispatch('change');
    } catch (error) {
      youtubeError = error.message;
    }
  }

  function songQueued({ detail }) {
    downloaded = null;
    link = '';
    youtubeMessage = `Added ${detail.artist} — ${detail.title} to the queue.`;
    dispatch('change');
  }
</script>

<section aria-label="Processing queue" class="queue">
  <p>Add local audio tagged with the artist and title or named “Artist - Title”, or choose a song from YouTube. Songs run one at a time.</p>
  <div class="controls">
    <label>Song language
      <select bind:value={language} disabled={addingSong}>
        {#each SUPPORTED_LANGUAGES as entry}<option value={entry.code}>{entry.label}</option>{/each}
      </select>
    </label>
    <input hidden type="file" multiple accept="audio/*,.wav,.mp3,.ogg,.m4a,.flac,.opus" bind:this={filesInput} on:change={addFiles} />
    <button disabled={addingSong} on:click={() => filesInput.click()}>Add audio files…</button>
  </div>
  <YouTubeAudioPicker bind:link action="Add to queue" disabled={addingSong} on:select={addYouTube} />
  {#if uploading}<p role="status">{uploading}</p>{/if}
  {#if youtubeMessage}<p role="status">{youtubeMessage}</p>{/if}
  {#if youtubeError}<p class="error" role="alert">{youtubeError}</p>{/if}
  {#each uploadErrors as error}<p class="error" role="alert">{error}</p>{/each}
  {#if connectionError}<p class="error" role="alert">{connectionError}</p>{/if}
  {#if items.length}
    <ol>
      {#each items as item (item.id)}
        <li>
          <div>
            <strong>{[item.artist, item.title].filter(Boolean).join(' – ') || item.filename}</strong>
            <span>{(item.state === 'generating' && steps[item.progress?.step]) || states[item.state]}{item.state === 'generating' && item.progress?.percent != null ? ` · ${item.progress.percent}%` : ''}</span>
            {#if item.error}<small class="error">{item.error}</small>{:else if item.alignment}<small>{item.alignment}</small>{/if}
          </div>
          {#if item.state === 'ready' || item.state === 'failed'}
            <button on:click={() => openSession(item)}>{item.state === 'ready' ? 'Review chart' : 'Open song'}</button>
          {/if}
        </li>
      {/each}
    </ol>
  {/if}
</section>

{#if transfer}
  <TransferModal title="Downloading from YouTube" status={transfer.status} percent={transfer.percent}
    on:cancel={() => transfer.abort.abort()} />
{/if}
{#if downloaded}
  <SongNameModal sessionId={downloaded.session_id} artist={downloaded.artist || ''} title={downloaded.title || ''}
    language={downloaded.language || language} language2={downloaded.language2 || ''}
    canCancel confirmLabel="Add to queue" saveSong={queueDownloadedSong}
    on:confirm={songQueued} on:cancel={discardDownloaded} />
{/if}

<style>
  .queue { background: #161b22; color: #d3dae3; border: 1px solid #30363d; border-radius: 10px; padding: 1rem; margin-bottom: 1.5rem; }
  p { margin: 0 0 .75rem; line-height: 1.5; font-size: .88rem; }
  .controls, label { display: flex; align-items: center; flex-wrap: wrap; gap: .6rem; }
  select, button { font: inherit; color: inherit; background: #21262d; border: 1px solid #484f58; border-radius: 5px; padding: .4rem .6rem; }
  button { cursor: pointer; color: #90caf9; }
  button:disabled { opacity: .5; }
  ol { list-style: none; padding: 0; margin-bottom: 0; }
  li { border-top: 1px solid #30363d; padding: .65rem 0; display: flex; justify-content: space-between; align-items: center; gap: .6rem; }
  li div { min-width: 0; overflow-wrap: anywhere; }
  li button { flex-shrink: 0; }
  span, small { display: block; color: #a7b3c2; font-size: .85rem; }
  .error { color: #ffaba2; }
</style>
