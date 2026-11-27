<script lang="ts">
 import {onDestroy} from 'svelte';
 import PhotoAlbumPicker from './PhotoAlbumPicker.svelte';
 import {call,media,formatBytes,dayLabel,type Photo,explain,revealPhoto} from './api';import Modal from './Modal.svelte';import Icon from './Icon.svelte';
 export let id:number;export let items:Photo[]=[];export let close:()=>void;
 export let revision:number;export let browseTag:(tag:string)=>void;
 let detail:Photo|undefined,error='',version=0,zoom=false;
 let albumPhoto:Photo|undefined, albumNotice='';
 $: currentIndex=items.findIndex(p=>p.id===id);
 async function show(photoId:number,r:number){
  const read=++version;error='';if(detail?.id!==photoId){zoom=false;detail=undefined;albumNotice=''}
  try{const data=await call<Photo>('photo',{id:photoId});if(read===version)detail=data}catch(e){if(read===version)error=explain(e)}
 }
 function step(direction:number){const i=currentIndex+direction;if(i>=0&&i<items.length)id=items[i].id}
 function keyboard(e:KeyboardEvent){if(albumPhoto)return;if(e.key==='ArrowLeft'){e.preventDefault();step(-1)}else if(e.key==='ArrowRight'){e.preventDefault();step(1)}}
 async function reveal(){try{await revealPhoto(id);error=''}catch(e){error=explain(e)}}
 $: show(id,revision);
 onDestroy(()=>++version);
</script>
<svelte:window on:keydown={keyboard}/>
<Modal title="Photo preview" wide close={close}>
 <div class="lightbox"><div class="light-head"><strong>{detail?.name||'Photo preview'}</strong><div class="button-row">{#if detail}<button class="soft-btn" on:click={()=>{albumPhoto=detail;albumNotice=''}}><Icon name="albums" size={16}/>Add to album</button><button class="circle-btn" title={zoom?'Fit in window':'Zoom in'} aria-label={zoom?'Fit in window':'Zoom in'} on:click={()=>zoom=!zoom}><Icon name="zoom" size={16}/></button>{/if}<button class="circle-btn" aria-label="Close preview" on:click={close}><Icon name="close" size={17}/></button></div></div>
 {#if albumNotice}<p class="album-notice" role="status"><Icon name="check" size={15}/>{albumNotice}</p>{/if}
 <div class="light-image" class:zoom>{#if detail}<img src={media('preview',detail.id)} alt={detail.name}/>{:else}<span>{error||'Preparing preview…'}</span>{/if}</div>
 <div class="light-foot"><div>{#if detail}<strong>{dayLabel(detail.captured)}</strong><small>{detail.width} × {detail.height} · {formatBytes(detail.bytes)} · {detail.format.toUpperCase()}</small><code>{detail.path}</code><button class="text-btn reveal" on:click={reveal}><Icon name="folders" size={14}/>Show in Explorer</button>{#if error}<small class="form-error" role="alert">{error}</small>{/if}{/if}</div>{#if items.length>1}<div class="pager"><small>{currentIndex+1} / {items.length}</small><button class="square-btn" aria-label="Previous photo" disabled={currentIndex<=0} on:click={()=>step(-1)}><Icon name="prev"/></button><button class="square-btn" aria-label="Next photo" disabled={currentIndex+1>=items.length} on:click={()=>step(1)}><Icon name="next"/></button></div>{/if}</div></div>
 {#if detail?.tags?.length}<section class="photo-tags" aria-label="Automatic tags"><small>Automatic tags</small><div>{#each detail.tags as t(t.name)}<button class:inferred={t.inferred} title={t.inferred?'Suggested from visual clues':'Browse matching photos'} on:click={()=>browseTag(t.name)}>{t.name}{#if t.inferred}<small>suggested</small>{/if}</button>{/each}</div></section>{/if}
</Modal>
{#if albumPhoto}
 <PhotoAlbumPicker photo={albumPhoto} close={()=>albumPhoto=undefined} saved={name=>{albumNotice='Added to '+name;albumPhoto=undefined}}/>
{/if}

<style>
 .album-notice{display:flex;align-items:center;gap:7px;background:#e5ecdf;color:var(--green);padding:7px 18px;margin:0}
 .light-head>strong{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 .light-head .button-row{flex:none}
</style>
