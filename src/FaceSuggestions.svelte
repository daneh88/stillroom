<script lang="ts">
 import {onDestroy} from 'svelte';
 import {call, countLabel, dayLabel, explain, media, type Inspect, type Person} from './api';
 import Icon from './Icon.svelte';

 interface Candidate {faceId:number;photoId:number;sourcePersonId:number;name:string;captured:string}
 interface Suggestions {items:Candidate[];total:number;exampleCount:number}
 type Decision='confirm'|'dismiss';

 export let person:Person;
 export let revision:number;
 export let inspect:Inspect;
 export let back:()=>void;

 const batchSize=16, maximum=100;
 let limit=batchSize, result:Suggestions|undefined;
 let reading=false, queued=false, alive=true, generation=0;
 let saving:number|undefined, savingDecision:Decision|undefined;
 let readError='', decisionError='', notice='';

 async function refresh(){
   queued=true;
   if(reading||saving!==undefined)return;
   reading=true;
   try{
     while(alive&&queued&&saving===undefined){
       queued=false;
       const started=generation;
       try{
         const next=await call<Suggestions>('face_suggestions',{id:person.id,limit});
         if(alive&&started===generation){result=next;readError=''}
       }catch(reason){
         if(alive&&started===generation)readError=explain(reason);
       }
     }
   }finally{reading=false}
 }
 // A revision arriving during a read schedules a follow-up without discarding
 // the first usable result. A completed decision invalidates older reads.
 $: if(revision>=0&&limit>0)void refresh();

 async function review(candidate:Candidate, decision:Decision){
   if(saving!==undefined)return;
   saving=candidate.faceId;savingDecision=decision;generation++;decisionError='';notice='';
   try{
     await call('review_face_suggestion',{id:person.id,faceId:candidate.faceId,
       sourcePersonId:candidate.sourcePersonId,decision});
     if(!alive)return;
     if(result)result={...result,items:result.items.filter(item=>item.faceId!==candidate.faceId),
       total:Math.max(0,result.total-1)};
     notice=(decision==='confirm'?'Confirmed the face in ':'Dismissed the face in ')+candidate.name+'.';
   }catch(reason){
     if(alive)decisionError=explain(reason);
   }finally{
     saving=undefined;savingDecision=undefined;
     if(alive)void refresh();
   }
 }
 onDestroy(()=>{alive=false});
</script>

<section class="match-page" data-face-suggestions>
 <button class="back-link" aria-label={'Back to '+person.name} on:click={back}><Icon name="back" size={15}/>{person.name}</button>
 <header class="page-head match-heading">
  <div><h1>Possible matches</h1><p>Choose the faces you recognise as {person.name}.</p></div>
  <div class="match-person"><img src={media('face',person.faceId)} alt=""/><div><strong>{person.name}</strong>{#if result}<small>{countLabel(result.exampleCount,'reference face')}</small>{/if}</div></div>
 </header>
 {#if readError}<div class="match-error" role="alert"><span>{readError}</span><button class="soft-btn" disabled={reading} on:click={refresh}>Try again</button></div>{/if}
 {#if decisionError}<p class="form-error" role="alert">{decisionError}</p>{/if}
 <p class="match-status" role="status">{notice}</p>
 {#if !result}
  {#if !readError}<p class="loading" role="status">Finding possible matches…</p>{/if}
 {:else if result.total===0}
  <div class="empty-small match-empty"><Icon name="search" size={25}/><h2>No suggestions right now</h2><p>New imports or more examples of {person.name} can bring up other matches.</p></div>
 {:else}
  <div class="group-heading"><h2>{countLabel(result.total,'suggestion')}</h2></div>
  <div class="match-grid">
   {#each result.items as candidate (candidate.faceId)}
    <article class="match-card" data-face-id={candidate.faceId} data-photo-id={candidate.photoId}>
     <button class="match-picture" on:click={()=>inspect(candidate.photoId)} aria-label={'Open full photo '+candidate.name} title="Open full photo">
      <img src={media('face',candidate.faceId)} alt="Suggested face" loading="lazy" decoding="async"/>
      <span><Icon name="zoom" size={15}/></span>
     </button>
     <div class="match-card-body">
      <strong title={candidate.name}>{candidate.name}</strong><small>{dayLabel(candidate.captured)}</small>
      <div class="match-actions">
       <button class="primary-btn" disabled={saving!==undefined} on:click={()=>review(candidate,'confirm')}><Icon name="check" size={14}/>{saving===candidate.faceId&&savingDecision==='confirm'?'Saving…':'Confirm'}</button>
       <button class="soft-btn" disabled={saving!==undefined} on:click={()=>review(candidate,'dismiss')}>{saving===candidate.faceId&&savingDecision==='dismiss'?'Saving…':'Dismiss'}</button>
      </div>
     </div>
    </article>
   {/each}
  </div>
  {#if result.total>result.items.length}
   <div class="more"><small>Showing {result.items.length} of {result.total} suggestions.</small>
    {#if limit<maximum}<button class="soft-btn" disabled={reading||saving!==undefined} on:click={()=>limit=Math.min(maximum,limit+batchSize)}>Show more suggestions</button>
    {:else}<small>Review faces to bring more suggestions into view.</small>{/if}
   </div>
  {/if}
 {/if}
</section>

<style>
 .match-heading{flex-wrap:wrap;gap:12px 24px}
 .match-heading>div:first-child{min-width:0;overflow-wrap:anywhere}
 .match-person{display:flex;align-items:center;gap:10px;max-width:100%;padding:7px 12px 7px 7px;border:1px solid var(--line);border-radius:8px;background:var(--soft)}
 .match-person img{width:42px;height:42px;border-radius:6px;object-fit:cover}
 .match-person strong,.match-person small{display:block;overflow-wrap:anywhere}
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
 .match-status:empty{margin:0;padding:0}
 .match-status:not(:empty){margin:0 0 16px;color:var(--green);font-size:13px}
 .match-empty{margin-top:18px}.match-empty :global(svg){color:var(--green)}
 .match-error{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:10px 12px;border-radius:6px;background:#f7eae1;color:#773e2e}
</style>
