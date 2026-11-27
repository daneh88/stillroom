<script lang="ts">
 import {onDestroy,tick} from 'svelte';
 import {call, countLabel, matchLabel, num, dayLabel, explain, media, type Inspect, type Person} from './api';
 import Icon from './Icon.svelte';
 import Modal from './Modal.svelte';

 type Strength='strong'|'weaker';
 interface Candidate {faceId:number;photoId:number;sourcePersonId:number;name:string;captured:string;strength:Strength}
 interface Suggestions {items:Candidate[];total:number;exampleCount:number;strongTotal:number;weakerTotal:number}
 interface Batch {id:number;token:string;count:number;conflicts:number}
 type Decision='confirm'|'dismiss'|'ignore'|'unignore';

 export let person:Person;
 export let revision:number;
 export let newFirst=false;
 export let unseenCount=0;
 export let inspect:Inspect;
 export let back:()=>void;

 const batchSize=16, maximum=100;
 let limit=batchSize, result:Suggestions|undefined;
 let strength:Strength='strong', loadedStrength:Strength|undefined;
 let reading=false, queued=false, alive=true, generation=0;
 let saving:number|undefined, savingDecision:Decision|undefined;
 let readError='', decisionError='', notice='';
 let lastIgnored:Candidate|undefined;
 let batch:Batch|undefined, preparing=false, accepting=false;
 const seen=new Set<number>();
 $: busy=saving!==undefined||preparing||accepting;

 async function markShown(page:Suggestions,started:number){
   await tick();
   if(!alive||result!==page||started!==generation)return;
   const faceIds=page.items.map(item=>item.faceId).filter(id=>!seen.has(id));
   if(faceIds.length){
     await call('mark_match_suggestions_seen',{id:person.id,faceIds});
     for(const id of faceIds)seen.add(id);
   }
 }

 async function refresh(){
   queued=true;
   if(reading||saving!==undefined||accepting)return;
   reading=true;
   try{
     while(alive&&queued&&saving===undefined&&!accepting){
       queued=false;
       const started=generation;
       try{
         const order=newFirst&&strength==='strong'?{newFirst:true,
           retainFaceIds:loadedStrength===strength?result?.items.map(item=>item.faceId):[] }:{};
         const next=await call<Suggestions>('face_suggestions',{id:person.id,limit,strength,...order});
         if(alive&&started===generation){
           result=next;loadedStrength=strength;readError='';
           if(strength==='strong')await markShown(next,started);
         }
       }catch(reason){
         if(alive&&started===generation)readError=explain(reason);
       }
     }
   }finally{reading=false}
 }
 // A revision arriving during a read schedules a follow-up without discarding
 // the first usable result. A completed decision invalidates older reads.
 $: if(revision>=0&&limit>0)void refresh();
 function selectStrength(next:Strength){
   if(strength===next||busy||batch)return;
   generation++;strength=next;limit=batchSize;readError='';void refresh();
 }
 function nextUnseen(){generation++;result=undefined;limit=batchSize;window.scrollTo(0,0);void refresh()}

 async function review(candidate:Candidate, decision:Decision){
   if(saving!==undefined||preparing||batch||accepting)return;
   saving=candidate.faceId;savingDecision=decision;generation++;decisionError='';
   try{
     await call('review_face_suggestion',{id:person.id,faceId:candidate.faceId,
       sourcePersonId:candidate.sourcePersonId,decision});
     if(!alive)return;
     if(result&&decision!=='unignore'){
       const count=candidate.strength==='strong'?'strongTotal':'weakerTotal';
       result={...result,items:result.items.filter(item=>item.faceId!==candidate.faceId),
         total:Math.max(0,result.total-1),[count]:Math.max(0,result[count]-1)};
     }
     lastIgnored=decision==='ignore'?candidate:undefined;
     if(decision==='ignore')notice='This face is now ignored in suggestions for everyone.';
     else if(decision==='unignore')notice='This face can appear in suggestions again.';
     else notice=(decision==='confirm'?'Confirmed the face in ':'Dismissed the face in ')+candidate.name+'.';
   }catch(reason){
     if(alive)decisionError=explain(reason);
   }finally{
     saving=undefined;savingDecision=undefined;
     if(alive)void refresh();
   }
 }
 async function prepareBatch(){
   if(strength!=='strong'||preparing||batch||saving!==undefined||accepting)return;
   preparing=true;decisionError='';
   try{
     const preview=await call<Batch>('preview_match_batch',{id:person.id});
     if(alive)batch=preview;
   }catch(reason){if(alive)decisionError=explain(reason)}
   finally{preparing=false}
 }
 function cancelBatch(){if(!accepting)batch=undefined}
 async function acceptBatch(){
   if(!batch||!batch.count||accepting)return;
   accepting=true;generation++;
   const preview=batch;
   try{
     const receipt=await call<{accepted:number;skipped:number}>('accept_match_batch',{id:person.id,token:preview.token});
     if(!alive)return;
     lastIgnored=undefined;
     notice='Accepted '+matchLabel(receipt.accepted)+' for '+person.name+'.';
     if(receipt.skipped)notice+=' '+countLabel(receipt.skipped,'suggestion')+(receipt.skipped===1?' was':' were')+' skipped because the library changed.';
     if(preview.conflicts)notice+=' Review the remaining faces individually.';
   }catch(reason){if(alive)decisionError=explain(reason)}
   finally{batch=undefined;accepting=false;if(alive)void refresh()}
 }
 onDestroy(()=>{alive=false});
</script>

<section class="match-page" data-face-suggestions>
 <button class="back-link" aria-label={'Back to '+person.name} on:click={back}><Icon name="back" size={15}/>{person.name}</button>
 <header class="page-head match-heading">
  <div><h1>Possible matches</h1><p>Choose the faces you recognise as {person.name}.</p></div>
  <div class="match-person"><img src={media('face',person.faceId)} alt=""/><div><strong>{person.name}</strong>{#if result}<small>{countLabel(result.exampleCount,'reference face')}</small>{/if}</div></div>
 </header>
 <div class="tabs strength-tabs" role="group" aria-label="Match strength">
   <button data-strength-filter="strong" class:active={strength==='strong'} aria-pressed={strength==='strong'} disabled={busy} on:click={()=>selectStrength('strong')}>Strong matches {#if result}<span>{num(result.strongTotal)}</span>{/if}</button>
   <button data-strength-filter="weaker" class:active={strength==='weaker'} aria-pressed={strength==='weaker'} disabled={busy} on:click={()=>selectStrength('weaker')}>Weaker matches {#if result}<span>{num(result.weakerTotal)}</span>{/if}</button>
 </div>
 {#if readError}<div class="match-error" role="alert"><span>{readError}</span><button class="soft-btn" disabled={reading} on:click={refresh}>Try again</button></div>{/if}
 {#if decisionError}<p class="form-error" role="alert">{decisionError}</p>{/if}
 <div class="match-status" role="status">{notice}{#if lastIgnored}<button class="text-btn" data-undo-ignore disabled={busy} on:click={()=>lastIgnored&&review(lastIgnored,'unignore')}>Undo</button>{/if}</div>
 {#if !result||loadedStrength!==strength}
  {#if !readError}<p class="loading" role="status">Finding possible matches…</p>{/if}
 {:else if result.total===0}
  <div class="empty-small match-empty"><Icon name="search" size={25}/>
   {#if !result.strongTotal&&!result.weakerTotal}<h2>No suggestions right now</h2><p>New imports or more examples of {person.name} can bring up other matches.</p>
   {:else if strength==='strong'}<h2>No strong matches right now</h2><p>Open Weaker matches to review other possible photos of {person.name}.</p>
   {:else}<h2>No weaker matches right now</h2>{/if}
  </div>
 {:else}
  <div class="group-heading match-tools"><h2>{countLabel(result.total,'suggestion')}</h2>
   {#if strength==='strong'}<button class="primary-btn" data-accept-all disabled={busy} on:click={prepareBatch}><Icon name="check" size={15}/>{preparing?'Checking matches…':'Accept all strong matches'}</button>{/if}
  </div>
  <div class="match-grid">
   {#each result.items as candidate (candidate.faceId)}
    <article class="match-card" data-face-id={candidate.faceId} data-photo-id={candidate.photoId} data-strength={candidate.strength}>
     <button class="match-picture" on:click={()=>inspect(candidate.photoId)} aria-label={'Open full photo '+candidate.name} title="Open full photo">
      <img src={media('face',candidate.faceId)} alt="Suggested face" loading="lazy" decoding="async"/>
      <span><Icon name="zoom" size={15}/></span>
     </button>
     <div class="match-card-body">
      <strong title={candidate.name}>{candidate.name}</strong><small>{dayLabel(candidate.captured)}</small>
      <div class="match-actions">
       <button class="primary-btn" disabled={busy} on:click={()=>review(candidate,'confirm')}><Icon name="check" size={14}/>{saving===candidate.faceId&&savingDecision==='confirm'?'Saving…':'Confirm'}</button>
       <button class="soft-btn" title={'Dismiss this suggestion for '+person.name} disabled={busy} on:click={()=>review(candidate,'dismiss')}>{saving===candidate.faceId&&savingDecision==='dismiss'?'Saving…':'Dismiss'}</button>
      </div>
      <button class="text-btn ignore-face" data-ignore-face title="Hide this face from suggestions for everyone" disabled={busy} on:click={()=>review(candidate,'ignore')}>{saving===candidate.faceId&&savingDecision==='ignore'?'Ignoring…':'Ignore this face'}</button>
     </div>
    </article>
   {/each}
  </div>
  {#if result.total>result.items.length}
   <div class="more"><small>Showing {result.items.length} of {result.total} suggestions.</small>
    {#if limit<maximum}<button class="soft-btn" disabled={reading||busy} on:click={()=>limit=Math.min(maximum,limit+batchSize)}>Show more suggestions</button>
    {:else if strength==='strong'&&newFirst&&unseenCount>0}<button class="soft-btn" disabled={reading||busy} on:click={nextUnseen}>Show next unseen suggestions</button>
    {:else}<small>Review faces to bring more suggestions into view.</small>{/if}
   </div>
  {/if}
 {/if}
</section>
{#if batch}
 <Modal title="Accept suggested matches" close={cancelBatch}>
  <div class="modal-body">
   <header class="modal-heading"><h2>{batch.count?'Accept '+matchLabel(batch.count)+'?':'Review these faces individually'}</h2></header>
   {#if batch.count}<p>Assign <strong>{matchLabel(batch.count)}</strong> to <strong>{person.name}</strong>. This includes eligible strong matches across all pages. Each accepted face becomes an example for future matches.</p>{/if}
   {#if batch.conflicts}<p>{countLabel(batch.conflicts,'suggested face')} {batch.conflicts===1?'shares a photo':'appear in photos'} with another possible match for {person.name}. Choose the correct face in each photo individually.</p>
   {:else if !batch.count}<p>There are no remaining suggestions for {person.name}.</p>{/if}
   <div class="modal-actions">
    <button class="soft-btn" disabled={accepting} on:click={cancelBatch}>{batch.count?'Cancel':'Back to matches'}</button>
    {#if batch.count}<button class="primary-btn" data-confirm-match-batch disabled={accepting} on:click={acceptBatch}>{accepting?'Accepting…':'Accept '+matchLabel(batch.count)}</button>{/if}
   </div>
  </div>
 </Modal>
{/if}

<style>
 .match-heading{flex-wrap:wrap;gap:12px 24px}
 .match-tools{justify-content:space-between;gap:12px;flex-wrap:wrap}
 .match-heading>div:first-child{min-width:0;overflow-wrap:anywhere}
 .match-person{display:flex;align-items:center;gap:10px;max-width:100%;padding:7px 12px 7px 7px;border:1px solid var(--line);border-radius:8px;background:var(--soft)}
 .match-person img{width:42px;height:42px;border-radius:6px;object-fit:cover}
 .match-person strong,.match-person small{display:block;overflow-wrap:anywhere}
 .strength-tabs button:disabled{cursor:wait}
 .match-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(202px,100%),1fr));gap:18px}
 .match-card{min-width:0;overflow:hidden;border:1px solid var(--line);border-radius:9px;background:#fff}
 .match-picture{width:100%;height:clamp(130px,17vh,190px);position:relative;display:grid;place-items:center;background:var(--panel);border:0;padding:9px;cursor:zoom-in}
 .match-picture img{height:100%;max-width:100%;min-height:0;aspect-ratio:1;object-fit:contain;border-radius:4px}
 .match-picture span{position:absolute;right:8px;bottom:8px;display:grid;place-items:center;width:27px;height:27px;border-radius:50%;background:var(--paper);color:var(--green);box-shadow:0 1px 3px #24352624}
 .match-picture:focus-visible{outline-offset:-3px}
 .match-card-body{padding:13px}
 .match-card-body>strong{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 .match-card-body>small{display:block;margin-top:3px}
 .match-actions{display:flex;gap:7px;flex-wrap:wrap;margin-top:12px}
 .match-actions button{min-height:32px;padding:5px 10px}
 .ignore-face{min-height:32px;padding:4px 0;margin-top:3px;color:var(--muted)}
 .match-status:empty{margin:0;padding:0}
 .match-status:not(:empty){margin:0 0 16px;color:var(--green);font-size:13px}
 .match-status button{margin-left:8px;text-decoration:underline}
 .match-empty{margin-top:18px}.match-empty :global(svg){color:var(--green)}
 .match-error{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:10px 12px;border-radius:6px;background:#f7eae1;color:#773e2e}
</style>
