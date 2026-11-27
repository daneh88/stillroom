<script lang="ts">
 import {onDestroy,onMount,tick} from 'svelte';
 import {call,countLabel,dayLabel,explain,media,type Inspect,type Photo,type Warn} from './api';
 import {emptyRule,layout,monthLabel,readGrid,rowAt,ruleCount,saveGrid,type GridPrefs,type GridRow,type TimelineIndex,type TimelineRule} from './timeline';
 import Icon from './Icon.svelte';
 import Modal from './Modal.svelte';
 import TimelineFilters from './TimelineFilters.svelte';

 export let query='',order:'oldest'|'newest'='newest',revision=0,emptyTitle='No photos found',emptyText='';
 export let inspect:Inspect;
 export let warn:Warn;
 type Item=Photo&{favourite:boolean;archived:boolean};
 type Collection='library'|'favourites'|'archive';
 let collection:Collection='library',rule=emptyRule(),prefs=readGrid(),filters=false,display=false;
 let index:TimelineIndex={days:[],stacks:{},total:0},first=true,error='',notice='';
 let grid:HTMLElement,rail:HTMLElement,width=800,viewport=720,relativeY=0,railHeight=0;
 let serial=0,generation=0,lastKey='',timer:ReturnType<typeof setTimeout>,frame=0,alive=true;
 let cache=new Map<number,Item>(),fetching=new Set<number>(),fresh=new Set<number>();
 let selecting=false,selected=new Set<number>(),dateEditor=false,date='',editing=false,stack:Item[]=[];
 let jumpMonth='',jumpY=-1;
 $: view=layout(index.days,Math.max(1,width),prefs);
 $: firstRow=rowAt(view.rows,relativeY);
 $: rendered=view.rows.slice(Math.max(0,firstRow-8),Math.min(view.rows.length,rowAt(view.rows,relativeY+viewport)+10));
 $: activeMonth=jumpMonth?Math.max(0,view.months.findIndex(m=>m.key===jumpMonth)):rowAt(view.months,relativeY);
 $: watch(query,order,collection,rule,prefs.stacks,revision);
 $: hydrate(rendered,generation);

 function measure(){
  cancelAnimationFrame(frame);
  frame=requestAnimationFrame(()=>{
   if(!alive||!grid)return;
   viewport=window.innerHeight;
   railHeight=rail?.getBoundingClientRect().height||0;
   relativeY=Math.max(0,railHeight-grid.getBoundingClientRect().top);
   if(jumpMonth&&Math.abs(window.scrollY-jumpY)>2)jumpMonth='';
  });
 }
 function jump(which:number){
  const month=view.months[which];if(!month||!grid)return;
  const dest=window.scrollY+grid.getBoundingClientRect().top+month.top-railHeight;
  jumpMonth=month.key;jumpY=Math.max(0,Math.min(dest,document.documentElement.scrollHeight-innerHeight));
  window.scrollTo({top:jumpY,behavior:'instant'});measure();
 }
 function watch(q:string,sort:string,c:Collection,r:TimelineRule,s:boolean,_revision:number){
  const key=JSON.stringify([q,sort,c,r,s]),reset=key!==lastKey;lastKey=key;
  if(reset){selected=new Set();jumpMonth='';notice='';if(!first)window.scrollTo({top:0,behavior:'instant'})}
  clearTimeout(timer);
  const request=++serial;
  timer=setTimeout(async()=>{
   try{
    const result=await call<TimelineIndex>('timeline_index',{query:q,order:sort,collection:c,stacks:s,...r});
    if(!alive||request!==serial)return;
    // Existing cards stay visible while a live scan refreshes their metadata.
    index=result;fetching=new Set();fresh=new Set();generation++;error='';
    if(selected.size){
     const remaining=new Set(result.days.flatMap(day=>day.ids));selected=new Set([...selected].filter(id=>remaining.has(id)));
    }
   }catch(e){if(alive&&request===serial){error=explain(e);warn(e)}}
   finally{if(alive&&request===serial){first=false;await tick();measure()}}
  },reset&&q?150:0);
 }
 async function hydrate(rows:GridRow[],epoch:number){
  const needed=rows.flatMap(r=>r.ids).filter(id=>!fresh.has(id)&&!fetching.has(id));
  if(!needed.length)return;
  for(const id of needed)fetching.add(id);
  try{
   const next=await call<Item[]>('timeline_items',{photoIds:needed});
   if(alive&&generation===epoch){
    // Keep the rendered window and a bounded set of recently scrolled photos.
    if(cache.size>900){
     const keep=new Set(rendered.flatMap(r=>r.ids));
     cache=new Map([...cache].filter(([id])=>keep.has(id)));fresh=new Set([...fresh].filter(id=>keep.has(id)));
    }
    for(const p of next){cache.set(p.id,p);fresh.add(p.id)}
    cache=cache;
   }
  }catch(e){if(alive&&generation===epoch){error=explain(e);warn(e)}}
  finally{if(generation===epoch)for(const id of needed)fetching.delete(id)}
 }
 function setPrefs(change:Partial<GridPrefs>){prefs={...prefs,...change};saveGrid(prefs);void tick().then(measure)}
 function select(id:number){const next=new Set(selected);if(next.has(id))next.delete(id);else next.add(id);selected=next}
 function toggleSelect(){selecting=!selecting;selected=new Set();display=false;notice=''}
 async function open(p:Item){
  if(selecting){select(p.id);return}
  if(index.stacks[p.id]){
   try{stack=await call<Item[]>('timeline_items',{photoIds:index.stacks[p.id]})}catch(e){warn(e)}
  }else{inspect(p.id,index.days.flatMap(day=>day.ids.map(id=>({id}))))}
 }
 async function flag(photoIds:number[],field:'favourite'|'archived',value:boolean){
  if(editing||!photoIds.length)return;
  editing=true;
  try{
   await call('set_photo_flag',{photoIds,field,value});
   for(const id of photoIds){const old=cache.get(id);if(old)cache.set(id,{...old,[field]:value})}
   cache=cache;
   if(selecting){selected=new Set();selecting=false}
   notice=countLabel(photoIds.length,'photo')+(field==='favourite'?(value?' added to favourites.':' removed from favourites.'):(value?' archived.':' returned to the timeline.'));
  }catch(e){warn(e)}finally{editing=false}
 }
 async function correct(){
  if(editing||!date||!selected.size)return;
  editing=true;
  try{await call('correct_photo_dates',{photoIds:[...selected],date});notice='Capture date updated.';selected=new Set();selecting=false;dateEditor=false}
  catch(e){warn(e)}finally{editing=false}
 }
 async function pick(id:number){
  editing=true;
  try{await call('set_stack_pick',{photoIds:[id]});stack=[];notice='Stack cover updated.'}
  catch(e){warn(e)}finally{editing=false}
 }
 onMount(()=>{measure()});
 onDestroy(()=>{alive=false;serial++;clearTimeout(timer);cancelAnimationFrame(frame)});
</script>
<svelte:window on:scroll={measure} on:resize={measure}/>
<div class="timeline-tools">
 <label class="collection"><select aria-label="Timeline collection" bind:value={collection}><option value="library">All photos</option><option value="favourites">Favourites</option><option value="archive">Archive</option></select></label>
 <div class="tool-actions">
  <button class="soft-btn" on:click={()=>{filters=true;display=false}}><Icon name="search" size={15}/>Filters{ruleCount(rule)?' · '+ruleCount(rule):''}</button>
  <button class="soft-btn" aria-expanded={display} on:click={()=>display=!display}><Icon name="timeline" size={16}/>Layout</button>
  <button class="soft-btn" aria-pressed={selecting} on:click={toggleSelect}>{selecting?'Done':'Select'}</button>
 </div>
</div>
{#if display}
 <section class="layout-settings" aria-label="Timeline layout">
  <label>Grid size <select aria-label="Grid size" value={prefs.size} on:change={e=>setPrefs({size:e.currentTarget.value as GridPrefs['size']})}><option value="small">Small</option><option value="medium">Medium</option><option value="large">Large</option></select></label>
  <label>Layout <select aria-label="Grid layout" value={prefs.grouped?'days':'flow'} on:change={e=>setPrefs({grouped:e.currentTarget.value==='days'})}><option value="flow">Continuous</option><option value="days">Group by day</option></select></label>
  <label><input type="checkbox" checked={prefs.stacks} on:change={e=>setPrefs({stacks:e.currentTarget.checked})}/> Stack similar shots</label>
 </section>
{/if}
{#if selecting}
 <div class="selection-bar"><strong>{selected.size} selected</strong>
  <button class="soft-btn" disabled={!selected.size||editing} on:click={()=>flag([...selected],'favourite',collection!=='favourites')}>{collection==='favourites'?'Remove from favourites':'Favourite'}</button>
  <button class="soft-btn" disabled={!selected.size||editing} on:click={()=>flag([...selected],'archived',collection!=='archive')}>{collection==='archive'?'Unarchive':'Archive'}</button>
  <button class="soft-btn" disabled={!selected.size||editing} on:click={()=>{date='';dateEditor=true}}>Change date</button>
 </div>
{/if}
{#if query&&!first}<p class="results-count">{countLabel(index.total,'result')}</p>{/if}
{#if notice}<p class="timeline-notice" role="status">{notice}</p>{/if}
{#if first}<p class="loading" role="status">Loading timeline…</p>
{:else if error}<p class="form-error" role="alert">{error} <button class="text-btn" on:click={()=>watch(query,order,collection,rule,prefs.stacks,revision)}>Retry</button></p>
{:else if !index.total}
 <div class="empty-small"><Icon name={query?'search':'photo'} size={25}/><h2>{collection==='archive'?'Your archive is empty':collection==='favourites'?'No favourites yet':ruleCount(rule)?'No photos match these filters':emptyTitle}</h2>
 <p>{collection==='archive'?'Archived photos stay available in albums and search.':collection==='favourites'?'Star a photo on the timeline to find it here.':ruleCount(rule)?'Try a different combination of people, dates or tags.':emptyText}</p></div>
{:else}
 <div class="date-rail" bind:this={rail} data-date-rail>
  <Icon name="calendar" size={16}/><select aria-label="Jump to month" value={activeMonth} on:change={e=>jump(Number(e.currentTarget.value))}>
   {#each view.months as month,i}<option value={i}>{monthLabel(month.key)}</option>{/each}
  </select>
  <input type="range" aria-label="Timeline date" aria-valuetext={monthLabel(view.months[activeMonth]?.key||'')} min="0" max={Math.max(0,view.months.length-1)} step="1" value={activeMonth} disabled={view.months.length<2} on:input={e=>jump(Number(e.currentTarget.value))}/>
 </div>
 <div class="timeline-grid" data-timeline-grid={prefs.size} bind:this={grid} bind:clientWidth={width} style:height={view.height+'px'} style:--cols={view.columns}>
  {#each rendered as row (row.top)}
   {#if row.heading}<h2 class="day-title" style:top={row.top+'px'}>{dayLabel(row.date,{weekday:'long',day:'numeric',month:'long',year:'numeric'})}</h2>
   {:else}
    <div class="timeline-row" style:top={row.top+'px'} style:height={view.side+'px'}>
     {#each row.ids as id (id)}
      {@const p=cache.get(id)}
      <div class="timeline-cell" class:chosen={selecting&&selected.has(id)}>
       {#if p}
        <button class="photo-tile" data-timeline-photo={id} title={p.name} aria-label={(selecting?'Select ':'Open ')+p.name} aria-pressed={selecting?selected.has(id):undefined} on:click={()=>open(p)}>
         <img src={media('thumb',id)} alt={p.name} decoding="async"/>
         {#if index.stacks[id]}<span class="tile-badge"><Icon name="duplicates" size={13}/>{index.stacks[id].length} shots</span>
         {:else if /^(mp4|mov|m4v|webm)$/i.test(p.format)}<span class="tile-badge"><Icon name="play" size={13}/>Video</span>{/if}
        </button>
        {#if selecting}<span class="selection-tick" class:yes={selected.has(id)}>{#if selected.has(id)}<Icon name="check" size={14}/>{/if}</span>
        {:else}<button class="star" class:starred={p.favourite} aria-label={(p.favourite?'Remove favourite ':'Favourite ')+p.name} aria-pressed={p.favourite} disabled={editing} on:click={()=>flag([id],'favourite',!p.favourite)}>{p.favourite?'★':'☆'}</button>{/if}
       {/if}
      </div>
     {/each}
    </div>
   {/if}
  {/each}
 </div>
{/if}
{#if filters}<TimelineFilters {rule} apply={v=>rule=v} close={()=>filters=false}/>{/if}
{#if dateEditor}
 <Modal title="Change capture date" close={()=>{if(!editing)dateEditor=false}}>
  <form class="modal-body" on:submit|preventDefault={correct}><h2>Change capture date</h2>
   <p>Set a catalogue date for {countLabel(selected.size,'photo')}. Each photo keeps its time of day and its original file.</p>
   <label class="form-field">Capture date<input type="date" bind:value={date} required/></label>
   <div class="modal-actions"><button class="soft-btn" type="button" disabled={editing} on:click={()=>dateEditor=false}>Cancel</button><button class="primary-btn" disabled={editing||!date}>Save date</button></div>
  </form>
 </Modal>
{/if}
{#if stack.length}
 <Modal title="Photo stack" close={()=>stack=[]}>
  <div class="modal-body"><header class="modal-heading"><h2>Photo stack</h2><button class="circle-btn" aria-label="Close stack" on:click={()=>stack=[]}><Icon name="close" size={16}/></button></header>
   <div class="stack-photos">{#each stack as p}<div><button class="stack-preview" title={p.name} on:click={()=>{const all=stack;stack=[];inspect(p.id,all)}}><img src={media('thumb',p.id)} alt={p.name}/></button><small>{p.name}</small>
    <button class="text-btn" aria-label={'Use '+p.name+' as top pick'} disabled={editing||!!index.stacks[p.id]} on:click={()=>pick(p.id)}>{index.stacks[p.id]?'Top pick':'Set as top pick'}</button></div>{/each}</div>
  </div>
 </Modal>
{/if}
<style>
 .timeline-tools,.tool-actions,.layout-settings,.selection-bar,.date-rail{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
 .timeline-tools{justify-content:space-between;gap:12px;margin-bottom:12px}
 select{font:inherit;color:var(--ink);background:var(--paper);border:1px solid var(--line);border-radius:6px;padding:6px 8px}
 .collection select{font-size:14px;font-weight:650;min-height:36px}.soft-btn[aria-pressed=true]{background:var(--tint)}
 .layout-settings,.selection-bar{padding:10px 12px;background:var(--soft);border:1px solid var(--line);border-radius:7px;margin-bottom:12px;gap:10px 18px}
 .layout-settings label{display:flex;align-items:center;gap:6px}.layout-settings input{accent-color:var(--green)}
 .selection-bar strong{margin-right:auto}.selection-bar .soft-btn{min-height:30px;padding:4px 8px}
 .timeline-notice{color:var(--green);margin:6px 0;font-size:13px}
 .date-rail{position:sticky;top:0;z-index:2;background:var(--paper);color:var(--muted);padding:8px 0;margin:4px 0 8px;flex-wrap:nowrap}
 .date-rail select{font-size:13px;border:0;background:var(--soft);max-width:48%}
 .date-rail input{flex:1;min-width:40px;accent-color:var(--green);cursor:pointer}
 .timeline-grid{position:relative;overflow-anchor:none}
 .timeline-row,.day-title{position:absolute;left:0;right:0}.day-title{font-family:inherit;font-size:18px;letter-spacing:-.02em;padding-top:10px}
 .timeline-row{display:grid;grid-template-columns:repeat(var(--cols),minmax(0,1fr));gap:6px}
 .timeline-cell{height:100%;overflow:hidden;position:relative;background:var(--panel);border-radius:5px}
 .timeline-cell .photo-tile{width:100%;height:100%;max-width:none}.photo-tile img{height:100%;width:100%;object-fit:cover;display:block}
 .photo-tile:focus-visible{outline-offset:-3px}
 .tile-badge,.star,.selection-tick{position:absolute;color:white;display:inline-flex;align-items:center;justify-content:center;background:#17231bd9}
 .tile-badge{left:6px;bottom:6px;padding:3px 7px;border-radius:5px;gap:4px;font-size:11px}
 .star,.selection-tick{width:30px;height:30px;right:6px;top:6px;border:0;border-radius:50%;font-size:20px}
 .star:not(.starred){opacity:0}.timeline-cell:hover .star,.timeline-cell:focus-within .star{opacity:1}
 .selection-tick{pointer-events:none;border:1px solid white;width:24px;height:24px}.selection-tick.yes{background:var(--green)}
 .chosen{outline:3px solid var(--green);outline-offset:-3px}.chosen img{padding:4px;border-radius:6px}
 .stack-photos{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:13px;max-height:60vh;overflow:auto;margin-top:12px}
 .stack-photos>div{min-width:0}.stack-photos small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.stack-preview{display:block;width:100%;padding:0;border:0;background:none}
 .stack-preview img{width:100%;height:100px;object-fit:cover;border-radius:5px}
 @media(hover:none){.star:not(.starred){opacity:1}}
</style>
