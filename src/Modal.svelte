<script lang="ts">
 import {onMount} from 'svelte';
 export let title:string;
 export let close:()=>void;
 export let wide=false;
 let dialog:HTMLDialogElement;
 onMount(()=>{dialog.showModal();const restore=document.activeElement;return ()=>{dialog?.close();if(restore instanceof HTMLElement&&restore.isConnected)restore.focus()}});
</script>
<dialog bind:this={dialog} class:wide aria-label={title} on:cancel={(event)=>{event.preventDefault();close()}}>
 <slot />
</dialog>
