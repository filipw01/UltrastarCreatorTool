<script>
  import { onDestroy, onMount } from 'svelte';
  import { deleteBgImage, deleteCover, getBgImageUrl, getCoverUrl, uploadBgImage, uploadCover } from '../services/api.js';

  export let id;
  const assets = [
    { label: 'Cover', width: 480, height: 480, url: getCoverUrl, upload: uploadCover, remove: deleteCover },
    { label: 'Background', width: 1920, height: 1080, url: getBgImageUrl, upload: uploadBgImage, remove: deleteBgImage },
  ];
  let previews = {};
  let error = '';
  let crop = null;
  let canvas;
  let zoom = 1;
  let horizontal = 0;
  let vertical = 0;
  let saving = false;

  $: if (crop && canvas) drawCrop(crop, canvas, zoom, horizontal, vertical);
  onDestroy(() => crop?.image.close());

  onMount(() => {
    for (const asset of assets) {
      const url = asset.url(id);
      fetch(url).then(response => {
        if (response.ok) previews = { ...previews, [asset.label]: url };
      }).catch(() => {});
    }
  });

  async function choose(asset, event) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = '';
    if (!file) return;
    error = '';
    try {
      const image = await createImageBitmap(file);
      cancelCrop();
      zoom = 1;
      horizontal = vertical = 0;
      crop = { asset, image };
    } catch (e) { error = e.message; }
  }

  function cancelCrop() {
    crop?.image.close();
    crop = null;
  }

  function drawCrop({ asset, image }, canvas, zoom, horizontal, vertical) {
    canvas.width = asset.width;
    canvas.height = asset.height;
    const scale = Math.max(canvas.width / image.width, canvas.height / image.height) * zoom;
    const width = image.width * scale;
    const height = image.height * scale;
    const left = (canvas.width - width) * (1 + horizontal / 100) / 2;
    const top = (canvas.height - height) * (1 + vertical / 100) / 2;
    canvas.getContext('2d').drawImage(image, left, top, width, height);
  }

  async function saveCrop() {
    const { asset } = crop;
    saving = true;
    try {
      const jpeg = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.9));
      if (!jpeg) throw new Error('Could not prepare the image.');
      await asset.upload(id, jpeg);
      previews = { ...previews, [asset.label]: asset.url(id) + '?t=' + Date.now() };
      cancelCrop();
    } catch (e) { error = e.message; }
    finally { saving = false; }
  }

  async function remove(asset) {
    try {
      await asset.remove(id);
      previews = { ...previews, [asset.label]: null };
      error = '';
    } catch (e) { error = e.message; }
  }
</script>

<details>
  <summary>Artwork</summary>
  {#if error}<p role="alert">{error}</p>{/if}
  {#each assets as asset}
    <div>
      {#if previews[asset.label]}<img src={previews[asset.label]} alt={asset.label} />{/if}
      <label>{asset.label} <input type="file" accept="image/*" disabled={saving} on:change={(event) => choose(asset, event)} /></label>
      {#if previews[asset.label]}<button on:click={() => remove(asset)}>Remove {asset.label.toLowerCase()}</button>{/if}
    </div>
  {/each}
  {#if crop}
    <section aria-label={`Crop ${crop.asset.label.toLowerCase()}`}>
      <canvas bind:this={canvas}></canvas>
      <label>Zoom <input type="range" min="1" max="4" step="0.05" bind:value={zoom} /></label>
      <label>Horizontal position <input type="range" min="-100" max="100" bind:value={horizontal} /></label>
      <label>Vertical position <input type="range" min="-100" max="100" bind:value={vertical} /></label>
      <button on:click={cancelCrop} disabled={saving}>Cancel crop</button>
      <button on:click={saveCrop} disabled={saving}>Save image</button>
    </section>
  {/if}
</details>

<style>
  details { margin-top: 1rem; }
  summary { cursor: pointer; }
  details div { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; padding-top: .75rem; }
  img { width: 4rem; height: 3rem; object-fit: contain; }
  label { display: grid; gap: .3rem; }
  input { max-width: 100%; }
  section { margin-top: .75rem; }
  canvas { display: block; max-width: 100%; max-height: 12rem; margin-bottom: .6rem; }
  p { color: #ffaba2; }
</style>
